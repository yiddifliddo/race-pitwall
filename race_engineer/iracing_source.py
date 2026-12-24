"""iRacing telemetry reader.

Reads iRacing's shared memory (the "Local\\IRSDKMemMapFileName" mapping the iRacing
SDK documents) and turns it into the same `Snapshot` the simulator produces (see
model.py). Standard library only. It only reads: it never writes to the mapping and
never sends the SDK's broadcast messages (those change things in the sim).

NOT YET CHECKED AGAINST THE LIVE GAME. iRacing was not installed when this was
written (December 2026). The layout comes from the public SDK: irsdk_defines.h and
irsdk_utils.cpp as copied in open-source projects (iRon, SIMRacingApps), pyirsdk and
the iracing-telem crate. The tests run it against a stand-in that writes the same
layout. Check it with

    python -m race_engineer.iracing_source

which prints the layout it finds and the raw values next to what the app makes of them.

The layout (all little-endian):
- A 112-byte header: version (2), status (bit 0 = connected), tick rate (60), a
  counter that goes up when the session text changes, where the session text and the
  variable list are, and up to four telemetry rows ("buffers"), each with the tick it
  holds and where it is. The sim writes the rows in turn; the newest complete one is
  the one with the highest tick. Newer SDK builds also write the tick a row is being
  written for (8 bytes into each buffer entry) before writing it; older ones leave 0.
- A list of 144-byte variable headers: type, offset in a row, count (64 for the
  per-car "CarIdx" arrays), name, description, unit. Variables are looked up by
  name, never by position, because the list changes between iRacing builds.
- The session text: YAML (track, sessions, drivers, sectors). It is not strict YAML
  (names with ':' or apostrophes are not quoted), so it is read by the small
  tolerant reader below, and only again when its counter changes.

How fields are interpreted (see IracingSource._snapshot):
- Places are the live order (laps done + distance round the lap) in a race, because
  iRacing's own position only changes at timing lines and is 0 before the green flag.
  In practice and qualifying, iRacing's position (best-lap order) is used. On the grid (a race
  until the leader starts lap 1: CarIdxLap 1 or more for a car once racing), the grid from the
  session text's qualifying results (QualifyResultsInfo: Position, and ClassPosition within each
  class), as CrewChief V4 reads it; after that it breaks a tie between cars level on the road
  (extra "grid_order" while it holds). NOT YET SEEN LIVE.
- The end of a session. A race: the chequered flag (SessionState checkered, or its bit). The white
  flag (SessionFlags 0x2) is the last lap: a timed iRacing race ends at the leader's first crossing
  after it, which can be a lap later than the first crossing after the clock (iRacing decides it on
  a predicted lap: CrewChief V4's notes), so the leader's laps at the flag are sent once it is out
  (extra "white_flag", "race_end_laps") and racelength allows for the extra lap until then. The
  clock may be set going again at the white flag or at 0: from then it is held (_race_clock).
  Practice, qualifying and warm-up: the lap in progress as the clock runs out still counts, so the
  session is over only once it is finished at the line (lapcount.ClockLap, as Le Mans Ultimate's:
  extra "clock_lap", "clock_lap_done") or at the cool-down, as CrewChief V4 has it. NOT YET SEEN LIVE.
- Cars never in the player's world: in a race, left out (never on the track this session). Outside
  a race (practice, qualifying, Lone Qualify, warm-up) a car with a place (CarIdxPosition, else the
  session's ResultsPositions Position), a best lap (CarIdxBestLapTime, else its FastestTime) or a
  results row is kept all the same, in the pits, its laps the larger of CarIdxLapCompleted and the
  results' LapsComplete: in Lone Qualify the other cars are on their own track, and a car can be in
  the garage since before the app began (result_rows; CrewChief V4 keeps them from the results the
  same way). Lone Qualify itself (SessionType "Lone Qualify", extra "lone_qualify"): no call is made
  about another car (traffic, slower classes, the blue flag, "Clear.", a stopped or slow car, an
  incident logged). NOT YET SEEN LIVE.
- The player not driving the car (extra "not_driving", model.NOT_IN_CAR): IsReplayPlaying at any
  clock ("replay": watching the race live, or the app started during a replay; one that goes back
  in time is a wait, REPLAY), or the player's car in the world with IsOnTrack false for OFF_CAR_S
  ("team-mate" in a team race, else "not in car"). The standings go on, from the CarIdx arrays; the
  player's own telemetry is not read as the car's (the fuel, the tread and temperatures, the repair
  and incident figures held at their last readings with the player driving, from the first moment
  IsOnTrack goes false, and in a replay with the car in the world; the speed, the pit road and the
  off-track reading from the CarIdx arrays; a replay with the car in the garage reads the garage as
  before), and extra "in_realtime" is False: the
  engineer takes no lap, fuel, tyre, practice or car book figure and makes no call (model.not_driven).
  The idea is CrewChief V4's (its fuel sums stop while a replay plays: "the data here tends to be
  junk"). NOT YET SEEN LIVE: what iRacing sends a team member who is not driving.
- Lap times are -1 or 0 when there is none: sent as None. iRacing may update a car's
  last lap time a moment after its lap count goes up, so on the update the lap
  count changes the reader sends its own time for the lap (from when the car crossed
  the line), and the game's own figure as soon as it arrives.
- Sector times: iRacing gives none. The player's are timed by the reader as the car
  crosses the split points in the session text (SplitTimeInfo), each crossing placed
  between two samples by session time, and given as each is done (cur_sectors) as well
  as with the lap (last_sectors). iRacing publishes no flag for a lap that will not
  count (the LapDelta..._OK variables say whether a delta is there, not whether the lap
  counts). The reader infers one: a lap on which the car was seen off the track
  (PlayerTrackSurface for the player, in OFF_TRACK_SEEN updates in a row; CarIdxTrackSurface
  for the others, in OFF_TRACK_SEEN_OTHERS) is sent as not counting (CarSnap.lap_counts False
  from then on, last_lap_counts False at the line; None otherwise), so it is no pace lap, best
  lap, sector best, practice data run or car book lap. A lap in the pit lane or out of the world
  (the garage, a tow) is not judged: it is no pace lap anyway. The player's lap is also marked by a
  1x (PlayerCarMyIncidentCount up by exactly 1, iRacing's four wheels off), as CrewChief V4 marks
  the lap invalid: not on the out-lap, not before a race's green, not while the player is not
  driving, and a 1x a moment after the line that belongs to an off already seen on the lap before
  is that lap's (_watch_incident). extra "lap_invalid_why" says which ("off_track", "incident_1x").
  A best lap iRacing gives that is a lap so marked is replaced by the best before it or the laps
  seen not marked (_own_best). iRacing itself counts such a lap in a race; this is the app's own
  reading for pace. NOT YET SEEN LIVE.
- Time gaps (CarSnap.est_frac): CarIdxEstTime, the time iRacing estimates each car takes to
  reach where it is on the lap, over its class's CarClassEstLapTime: the share of the lap's time
  used. Sent only when the car is in the world, the figure is between 0 and the class's lap (a
  little over is taken as the line) and it is within EST_FRAC_SLACK of the car's lap distance
  (across the line the two can disagree for an update). The engineer turns gaps into seconds with
  it until its own lap profile has a lap. NOT YET SEEN LIVE.
- Speed of other cars: iRacing gives only the player's; the others are worked out
  from how fast their lap distance changes. iRacing sends the odd wild speed (over 400 m/s for
  the player; other cars' positions jump when the network corrects them): a speed that is not
  possible, over SPEED_MAX_MS (110 m/s) or below SPEED_MIN_MS (-20 m/s), CrewChief V4's limits,
  is never used. The car keeps its last good speed (the map's slow check too: a spike neither
  counts for the map nor throws away the lap being drawn).
- Classes: one class per CarClassID (class_names), named by the first short name a car of
  that class has (CarClassShortName, mapped as CLASS_NAMES), else a class word in one of its
  cars' names, else "Class <id>"; two class IDs never share a name, and WeekendInfo
  NumCarClasses 1 makes every car the player's class, as CrewChief V4 keys classes.
- A car slot (CarIdx) taken over by a different driver outside a team race (its CarNumber,
  UserID or CarPath changed; one missing for an update is no change: new_driver) starts a fresh
  record, as CrewChief V4 rebuilds its opponent: no stops, lap timing or speed carried over.
- The telemetry arrays hold 64 cars unless iRacing's app.ini has irsdkLogAllCar=1 ([Misc]).
  A car past them is not in the telemetry; the player's own car past them is said plainly on
  Main (PAST_ARRAYS) instead of waiting for the car for good. The app never edits app.ini.
- Fuel capacity is DriverCarFuelMaxLtr x DriverCarMaxFuelPct (a series can limit the
  tank). iRacing has no virtual energy: energy_pct is always None.
- Tyre tread: iRacing measures tyre wear only when the car is in its pit stall (it is
  said to stay flat on track; not yet seen here). So the tread on screen is the last
  measurement, and the app never gets a wear rate from it: the Engineer's tyre
  tracker only learns a rate from laps that are not in the pits and use some tread,
  and with iRacing no such lap exists. Tyre warnings and tyre-limited plans therefore
  do not appear with iRacing; the tread and the count of sets used still do. The snapshot
  says so (extra "tread_live" False), so a spin is never read as tread lost on track.
  New tyres are not measured until the next visit to the stall either, so a tyre change is
  inferred as CrewChief V4 does it (StallTyres): a tyre's PitSvFlags change bit clearing in the
  stall (PlayerCarInPitStall, else the player's CarIdxTrackSurface) while the car may be
  serviced (SessionFlags Servicible) and no required repair is left (PitRepairLeft <= 0). That
  tyre is shown new (100% left) at once and the set counted then (extra "tyre_change"), until
  the next stall reading. A garage visit (IsInGarage) resets the tyres in iRacing without the
  telemetry showing it: all four new. NOT YET SEEN LIVE.
- Tyre temperatures: the carcass (LFtempCL/CM/CR...), the hottest of the three strips as
  CrewChief takes it, measured only in the pit stall too. So none is sent as live
  (tyre_temps_c None): the last stall reading goes with its age and the tyres changed since
  (extra "tyre_stall"), for STALL_KEEP_S (2 minutes, as CrewChief) once the car has left
  the stall, and the radio says it once after the stop. Extra "oval" (WeekendInfo TrackType):
  cold tyres are no warning there. NOT YET SEEN LIVE.
- Incidents and damage (hits.py): PlayerCarMyIncidentCount, the player's incident points
  so far (extra "incident_points"), PitRepairLeft, the required repair still to do in the
  pits in seconds (extra "pit_repair_s"), and PitOptRepairLeft, the optional repair
  ("pit_opt_repair_s"). Each optional: left out only when the build does not publish it; a
  published repair time is sent as read, 0 included (0 = nothing left to repair). NOT YET SEEN LIVE.
- Weather (Snapshot.weather): TrackWetness (iRacing's 7 words, mapped to 0..1), Precipitation
  (normalised: 0..1 or 0..100 is not yet known), WeatherDeclaredWet, Skies, TrackTempCrew (else
  TrackTemp), AirTemp and WindVel. Every car's compound from CarIdxTireCompound, named through the
  player's DriverTires list: "game" for cars of the player's model, "mapped" (a guess) for other
  models in the player's class, and none for other classes (their tyre lists differ: worked out
  at their stops instead). PitSvTireCompound is the compound set for the next stop, and only when
  PitSvFlags ticks a tyre change (else "No Change", as Le Mans Ultimate's menu). No forecast is
  published.
- The fuel set in the pit menu (extra "pit_menu_fuel", pit_menu_fuel): PitSvFuel, the litres to ADD,
  only when PitSvFlags ticks fuel (FuelFill, 0x10; else none goes in), checked against the next stop
  as Le Mans Ultimate's FUEL item (menufuel.py), and the stop's longest fill is the menu's (not a
  full tank) for the rejoin's range. CrewChief V4 reads the same two variables. NOT YET SEEN LIVE.
- flag is "yellow" only under a full-course caution (the caution bits), with all
  three sectors yellow. A local yellow (shown to the driver near an incident) lights
  the player's own sector only.
- The map: live iRacing telemetry has no position for other cars, and probably not
  for the player either (Lat/Lon are said to be in iRacing's .ibt files only). The
  outline is recorded from the player's own car over one clean lap: from Lat/Lon if
  the sim publishes them, else by dead reckoning (distance from LapDist, direction
  from YawNorth), closed at the line. A lap that begins within MAP_PIT_MARGIN_S of being on
  pit road, or runs onto it within that time after the line, is not used (the pit exit and
  entry roads are off the racing line). Every car is then drawn on that outline at its
  lap distance. It is saved in the `tracks/` folder like the Le Mans Ultimate maps, as
  "iracing-<track>.json" so the two games' maps of the same track never mix, marked
  "outline_v": 2; a map saved without the mark is shown until the next clean lap replaces it.
"""
from __future__ import annotations

import bisect
import ctypes
import json
import math
import struct
import sys
import time
from collections import deque
from ctypes import Structure, c_size_t, c_ulong, c_ushort, c_void_p, sizeof
from dataclasses import dataclass
from pathlib import Path

from .lapcount import ClockLap
from .model import CarSnap, Snapshot, SourceNotReady
from .stopwatch import driver_key
from .weather import IRACING_WET_WORDS, IRACING_WETNESS, Weather, finite, norm_precip, unit

MAP_NAME = "Local\\IRSDKMemMapFileName"
SDK_VERSION = 2
HEADER_BYTES = 112
VAR_HEADER_BYTES = 144
MAX_BUFS = 4
STATUS_CONNECTED = 1
UNLIMITED_LAPS = 32767                       # IRSDK_UNLIMITED_LAPS: no lap limit
UNLIMITED_TIME = 604800.0                    # IRSDK_UNLIMITED_TIME: no time limit (one week)

# irsdk_VarType -> (struct code, bytes per value)
VAR_TYPES = {0: ("c", 1), 1: ("?", 1), 2: ("i", 4), 3: ("I", 4), 4: ("f", 4), 5: ("d", 8)}

# irsdk_SessionState
STATE_RACING, STATE_CHECKERED, STATE_COOLDOWN = 4, 5, 6
# irsdk_Flags (SessionFlags)
FLAG_CHECKERED = 0x0001
FLAG_WHITE = 0x0002                          # the white flag: the race's last lap (iRacing's white-flag rule)
FLAG_YELLOW = 0x0008                         # local yellow
FLAG_YELLOW_WAVING = 0x0100                  # local yellow, waved
FLAG_CAUTION = 0x4000                        # full-course caution
FLAG_CAUTION_WAVING = 0x8000                 # full-course caution being set up
FLAG_BLUE = 0x0020                           # blue flag shown to the player (SessionFlags)
FLAG_BLACK = 0x00010000                      # black flag: a penalty to serve (CarIdxSessionFlags) ...
FLAG_FURLED = 0x00080000                     # ... unless furled: a slow-down warning, no stop (CrewChief's reading)
FLAG_SERVICIBLE = 0x00040000                 # SessionFlags: the car may be serviced in the pits
PIT_SV_TYRE_BITS = 0x0F                      # PitSvFlags: LF, RF, LR, RR tyre change ticked
PIT_SV_WHEEL_BITS = (0x01, 0x02, 0x04, 0x08) # ... each tyre's bit, FL FR RL RR
PIT_SV_FUEL_FILL = 0x10                      # PitSvFlags: fuel ticked (PitSvFuel, the litres to add, goes in)
STALL_KEEP_S = 120.0         # a pit stall tyre reading is shown and said this long after it was taken (CrewChief's 2 minutes)
# irsdk_TrkLoc (CarIdxTrackSurface)
SURF_NOT_IN_WORLD, SURF_PIT_STALL, SURF_ON_TRACK = -1, 1, 3
SURF_APPROACHING_PITS = 2                    # irsdk_TrkLoc: the approach to the pit lane (limiter.py)
SURF_OFF_TRACK = 0                           # irsdk_TrkLoc: off the track (the stopped or slow car call, hazards.py)
OFF_TRACK_SEEN = 1           # the player off the track in this many updates in a row: the lap does not count for pace
OFF_TRACK_SEEN_OTHERS = 2    # ... another car (its position comes over the network: one odd reading is not an off)
INCIDENT_LAG_S = 3.0         # a 1x this soon after the line, the car seen off on the lap before and not since: that lap's
BEST_TOLERANCE_S = 0.0005    # the player's best lap this close to a lap marked not counted is that lap
EST_FRAC_SLACK = 0.25        # CarIdxEstTime's share of the lap this far from the lap distance: not used
# irsdk_EngineWarnings: the pit speed limiter switched on (limiter.py)
ENGINE_PIT_LIMITER = 0x10

def black_flag(v, player_id: int, session_flags: int = 0, qualifying: bool = False) -> dict:
    """The player's penalty from the black flag in CarIdxSessionFlags, as penalties.py reads it, and
    the slow-down warning of a furled black flag.

    A penalty to serve (a drive-through or stop-and-go: the telemetry does not say which) only when
    the Black bit is set and the Furled bit (0x80000) is not. A furled black flag is iRacing's
    warning for a cut or a blocking move: slow down or give the place back, never a stop. CrewChief
    reads it so (its iRacing game state mapper: a pit stop only for Black without Furled, a
    slow-down for Furled outside qualifying); the bits are the same in the player's
    SessionFlags (`session_flags`, as CrewChief reads them) and CarIdxSessionFlags, so Furled in
    either counts. In qualifying (`qualifying`) a furled flag is neither a penalty nor a slow-down,
    as CrewChief has it: "slow_down" False. NOT YET SEEN LIVE."""
    if not v.has("CarIdxSessionFlags") or player_id < 0:
        return {"penalties": None}
    flags = v.array("CarIdxSessionFlags", player_id + 1, 0)
    mine = _int(flags[player_id], 0)
    furled = bool((mine | _int(session_flags, 0)) & FLAG_FURLED)
    black = bool(mine & FLAG_BLACK) and not furled
    return {"penalties": 1 if black else 0, "penalty_kind": "black flag" if black else None,
            "penalty_reason": None, "penalty_stop_s": None, "slow_down": furled and not qualifying}


def is_oval(weekend: dict) -> bool:
    """An oval or a super speedway (WeekendInfo TrackType), as CrewChief reads it for its oval logic.
    iRacing's oval track types: "short oval", "mile oval", "medium oval", "dirt oval", "oval", and
    "super speedway" (Daytona, Talladega), which has no "oval" in its name."""
    kind = str(weekend.get("TrackType") or "").lower()
    return "oval" in kind or "speedway" in kind


def limiter_values(v, weekend: dict, driving: bool = True) -> dict:
    """The pit limiter (limiter.py): {"limiter": {"available", "on", "live", "near_pits"}}, or {} when
    the build does not publish EngineWarnings. On: its pit speed limiter bit (0x10). Available: not on
    an oval or a super speedway (WeekendInfo TrackType; iRacing does not say which cars have a
    limiter, and CrewChief takes none on ovals). Live: the player in the car (IsOnTrack) and driving
    it (`driving`: no replay playing, at live time too, and no team-mate's stint: extra
    "not_driving" None; a replay gone back in time is never read at all). Near the pits: on the
    approach to the pit lane (PlayerTrackSurface 2). NOT YET SEEN LIVE."""
    if not v.has("EngineWarnings"):
        return {}
    oval = is_oval(weekend)
    return {"limiter": {"available": not oval, "on": bool(_int(v.get("EngineWarnings"), 0) & ENGINE_PIT_LIMITER),
                        "live": bool(v.get("IsOnTrack")) and driving,
                        "near_pits": _int(v.get("PlayerTrackSurface"), SURF_ON_TRACK) == SURF_APPROACHING_PITS}}


def repair_values(v) -> dict:
    """The player's incident points and the repair still to do in the pits (see the notes at the top):
    {"tread_live": False, "pit_repair_s": ..., "pit_opt_repair_s": ..., "incident_points": ...}. A
    variable the build does not publish is left out; a published repair time is sent whenever it is
    read, 0 included (0 = nothing left to repair, so a done repair clears the old figure)."""
    out: dict = {"tread_live": False}        # iRacing measures tread in the pit stall only
    for name, key in (("PitRepairLeft", "pit_repair_s"), ("PitOptRepairLeft", "pit_opt_repair_s")):
        x = _num(v.get(name))                # None when the build does not publish it
        if x is not None and 0 <= x < 36000:
            out[key] = round(x, 1)
    points = _int(v.get("PlayerCarMyIncidentCount"))
    if points is not None and points >= 0:
        out["incident_points"] = points
    return out


def pit_menu_fuel(v) -> dict | None:
    """The fuel set in iRacing's pit menu, in the form menufuel.py reads (as Le Mans Ultimate's FUEL item,
    lmu_source.parse_pit_fuel): {"set_l", "text", "shown", "unit", "laps", "add", "top_l", "steps",
    "ticked", "menu_l"}. PitSvFuel is the litres to ADD at the stop, and only when the fuel box is
    ticked (PitSvFlags' FuelFill bit, 0x10): else nothing goes in, whatever amount the menu keeps
    ("set_l" 0, "ticked" False). "menu_l": the amount the menu holds, ticked or not. iRacing fills only
    to the tank's limit (menufuel.py caps what goes in at the room in the tank). None when either
    variable is not published, its unit is not litres (an electric car's kWh) or the value is no
    amount. The idea and the bits are CrewChief V4's (iRacingData, PitServiceFlag; MIT licence), the
    code this app's own. Read only: the app never changes the pit menu. NOT YET SEEN LIVE."""
    if not (v.has("PitSvFuel") and v.has("PitSvFlags")):
        return None
    var = v.vars.get("PitSvFuel") if isinstance(getattr(v, "vars", None), dict) else None
    unit = str(getattr(var, "unit", "") or "").strip().lower()
    if unit and unit not in ("l", "litre", "litres", "liter", "liters"):
        return None                              # kWh (an electric car) or a unit not known: not fuel litres
    amount = _num(v.get("PitSvFuel"))
    if amount is None or not 0.0 <= amount < 1000.0:
        return None
    amount = round(amount, 1)
    ticked = bool(_int(v.get("PitSvFlags"), 0) & PIT_SV_FUEL_FILL)
    add = amount if ticked else 0.0
    shown = f"{add:.0f}" if abs(add - round(add)) < 1e-6 else f"{add:.1f}"
    return {"set_l": add, "text": f"+{shown}L" if ticked else "+0L, fuel not ticked", "shown": add,
            "unit": "L", "laps": None, "add": True, "top_l": None, "steps": [], "ticked": ticked,
            "menu_l": amount}


def tyre_temps(v) -> list[float] | None:
    """Each tyre's carcass temperature in C, FL FR RL RR: the hottest of its three strips (LFtempCL,
    CM, CR...), as CrewChief takes it (its TyreData max temperature). iRacing measures these only in
    the pit stall (StallTyres)."""
    out = []
    for w in WHEELS:
        pts = [v.get(f"{w}tempC{s}") for s in "LMR"]
        pts = [float(x) for x in pts if isinstance(x, (int, float)) and math.isfinite(x)]
        if not pts:
            return None
        out.append(round(max(pts), 1))
    return out if any(x > 0 for x in out) else None


def _tyre_temp_fields(temps: list[float] | None) -> dict:
    """The tyre temperature fields as Le Mans Ultimate's (lmu_source.tyre_temps): THE figure, and the
    layer it is. iRacing sends none of them live (its temperatures are a pit stall reading: StallTyres,
    extra "tyre_stall"), so the live calls, the lap peak and the lap log never take an old reading
    for a live one."""
    return {"tyre_temps_c": temps, "tyre_temps_from": "carcass" if temps else None,
            "tyre_carcass_c": temps, "tyre_inner_c": None, "tyre_surface_c": None}


class StallTyres:
    """iRacing's tyre figures, which it measures only with the car in its pit stall (CrewChief V4's
    model of them, our own code): the tread and the carcass temperatures read there, the tyres changed
    there, and a garage visit. Fed every update (update()); NOT YET SEEN LIVE.

    - A reading: in the stall, the tread or the temperatures differ from what was read before (or
      are first seen there). One a visit to the stall (seq goes up once; later figures in the same
      visit update it), timed from its first figures. Shown and said for STALL_KEEP_S after that, then
      no more (CrewChief drops it 2 minutes after the pit entry: older says nothing sensible).
    - A tyre change (CrewChief's inference): in the stall, a tyre's PitSvFlags change bit, set in the
      update before, now clear, while the car may be serviced (SessionFlags Servicible) and no
      required repair is left (PitRepairLeft <= 0). The telemetry never measures the new tyre until
      the next visit to the stall, so it is shown as new (100% left) from then, until its tread reads
      differently after this visit. Each visit with a change is one fitting ("n", with the wheels
      changed in it): the tyre tracker counts the set then. (Unticking a tyre in the stall reads as
      a change too, and a change made while the car went to the garage is missed: CrewChief says so.)
    - A garage visit (IsInGarage): iRacing resets the tyres, the telemetry does not show it. All four
      are new from then, counted as one fitting if any was worn, and the reading is dropped.
    """

    def __init__(self):
        self.raw: list[float] | None = None       # the tread as last read (100 = new)
        self.raw_c: list[float] | None = None     # the temperatures as last read
        self.held: list[tuple | None] = [None] * 4   # a tyre shown as new: (its tread read then, the visit)
        self.visit = 0                            # visits to the stall or the garage
        self.parked = False                       # in the stall or the garage now
        self.measured = False                     # a reading taken on this visit
        self.reading: dict | None = None          # {"seq", "at_s", "temps_c", "tread_pct", "new", "lap"}
        self.seq = 0
        self.change = {"n": 0, "wheels": [False] * 4}   # fittings so far, and the wheels of the last
        self._changed_visit: int | None = None    # the visit the last fitting was made on
        self._ticked: int | None = None           # the tyre bits in the update before, in the stall
        self._garage = False

    def update(self, t: float, tread: list[float] | None, temps: list[float] | None, in_stall: bool,
               in_garage: bool = False, sv_flags: int | None = None, repair_left: float | None = None,
               servicible: bool = True, lap: int | None = None) -> None:
        parked = in_stall or in_garage
        if parked and not self.parked:
            self.visit += 1
            self.measured = False
        self.parked = parked
        if in_garage:
            if not self._garage:
                shown = self.tread(tread)
                if shown is not None and any(x < 99.5 for x in shown):
                    self._fit([True] * 4)
                self.reading = None                # CrewChief: iRacing resets the tyres, so its state goes
            self.held = [(None if tread is None else tread[i], self.visit) for i in range(4)]
        self._garage = in_garage
        if in_stall and not in_garage:
            new_t = tread is not None and (self.raw is None or _differs(tread, self.raw))
            new_c = temps is not None and (self.raw_c is None or _differs(temps, self.raw_c))
            if new_t or new_c:
                if not self.measured:
                    self.measured, self.seq = True, self.seq + 1
                    self.reading = {"seq": self.seq, "at_s": t, "new": [False] * 4, "lap": lap}
                if self.reading is not None:
                    self.reading.update(temps_c=None if temps is None else list(temps),
                                        tread_pct=None if tread is None else [round(x, 1) for x in tread])
            # A tyre changed: its bit was set in the update before and is clear now (CrewChief's guard).
            bits = None if sv_flags is None else _int(sv_flags, 0) & PIT_SV_TYRE_BITS
            if bits is not None and self._ticked is not None and servicible and (repair_left is None or repair_left <= 0):
                done = [bool(self._ticked & b) and not bits & b for b in PIT_SV_WHEEL_BITS]
                if any(done):
                    self._fit(done, tread)
            self._ticked = bits
        else:
            self._ticked = None
        # A tyre shown as new is read again only once its tread reads differently after the visit it
        # was changed on (the next stall's figures).
        for i, h in enumerate(self.held):
            if h is None:
                continue
            if parked and h[1] == self.visit:
                if tread is not None:
                    self.held[i] = (tread[i], h[1])  # figures that came on the same visit: still the old tyre
            elif tread is not None and h[0] is not None and abs(tread[i] - h[0]) > 1e-6:
                self.held[i] = None
            elif tread is not None and h[0] is None:
                self.held[i] = (tread[i], h[1])
        if tread is not None:
            self.raw = list(tread)
        if temps is not None:
            self.raw_c = list(temps)

    def _fit(self, wheels: list[bool], tread: list[float] | None = None) -> None:
        """New tyres on these wheels (a change in the stall, or the garage)."""
        tread = tread if tread is not None else self.raw
        for i, on in enumerate(wheels):
            if on:
                self.held[i] = (None if tread is None else tread[i], self.visit)
        if self._changed_visit == self.visit:
            # Another tyre of the same stop: the same fitting, with one more wheel.
            self.change = {"n": self.change["n"], "wheels": [a or b for a, b in zip(self.change["wheels"], wheels)]}
        else:
            self.change = {"n": self.change["n"] + 1, "wheels": list(wheels)}
        self._changed_visit = self.visit
        if self.reading is not None:
            self.reading["new"] = [a or b for a, b in zip(self.reading["new"], wheels)]

    def tread(self, tread: list[float] | None) -> list[float] | None:
        """The tread to show: as read, with a tyre fitted since its last reading at 100 (new)."""
        if tread is None:
            return [100.0] * 4 if all(h is not None for h in self.held) else None
        return [100.0 if h is not None else x for x, h in zip(tread, self.held)]

    def stall(self, t: float, in_stall: bool) -> dict | None:
        """The last reading for the screens and the radio (extra "tyre_stall"), None with none, or
        once the car has left the stall and it is STALL_KEEP_S old: {"seq", "at_s", "age_s", "temps_c",
        "tread_pct" (as read then: the tyres it was taken on), "new" (the tyres changed since), "lap",
        "in_stall"}."""
        r = self.reading
        if r is None or (not in_stall and t - r["at_s"] > STALL_KEEP_S):
            return None
        return dict(r, new=list(r["new"]), age_s=round(max(0.0, t - r["at_s"]), 1), in_stall=bool(in_stall))


def _differs(a: list[float], b: list[float]) -> bool:
    return len(a) != len(b) or any(abs(x - y) > 1e-6 for x, y in zip(a, b))


def out_reasons(session: dict) -> dict[int, str]:
    """Cars out of the race (the session's ResultsPositions: ReasonOutId not 0), car index -> reason."""
    out = {}
    for r in _list(session.get("ResultsPositions")):
        if isinstance(r, dict) and _int(r.get("ReasonOutId"), 0) not in (0, None):
            reason = str(r.get("ReasonOutStr") or "").strip()
            out[_int(r.get("CarIdx"), -1)] = reason if reason and reason.lower() != "running" else "dnf"
    return out


def result_rows(session: dict) -> dict[int, dict]:
    """The session's results (SessionInfo ResultsPositions), car index -> {"pos": Position, 1 up, or 0,
    "laps": LapsComplete, "best": FastestTime, "last": LastTime (seconds, None with none)}. Outside a
    race they keep a car that is never in the player's world (Lone Qualify, or in the garage since
    before the app began) in the standings, as CrewChief V4 keeps it (its place from CarIdxPosition,
    else the results' Position; its laps from the results when the live count lags)."""
    out = {}
    for r in _list(session.get("ResultsPositions")):
        if not isinstance(r, dict):
            continue
        idx = _int(r.get("CarIdx"), -1)
        if idx is None or idx < 0:
            continue
        best, last = _num(r.get("FastestTime")), _num(r.get("LastTime"))
        out[idx] = {"pos": max(0, _int(r.get("Position"), 0) or 0), "laps": max(0, _int(r.get("LapsComplete"), 0) or 0),
                    "best": best if best and best > 0 else None, "last": last if last and last > 0 else None}
    return out


def grid_order(info: dict, classes: dict[int, str]) -> dict[int, int]:
    """The grid from the qualifying results (the session text's QualifyResultsInfo Results), car index ->
    grid rank 1 up: overall in their Position order (0 up, as CrewChief V4 reads it, +1), and within
    each class in its ClassPosition order. `classes`: car index -> the class shown. A car's overall
    slot is kept and the class's cars are put into its slots in their class order, so the class places
    (counted down the overall order) are the qualifying class places too. Cars with no row are left
    out (placed after, as before). {} with no qualifying results (none run, or none written yet)."""
    rows = []
    for r in _list(_dict(info.get("QualifyResultsInfo")).get("Results")):
        if not isinstance(r, dict):
            continue
        idx, pos = _int(r.get("CarIdx"), -1), _int(r.get("Position"))
        if idx is None or idx < 0 or idx not in classes or pos is None or pos < 0:
            continue
        cpos = _int(r.get("ClassPosition"))
        rows.append((pos, cpos if cpos is not None and cpos >= 0 else 10 ** 4, idx))
    rows.sort()
    if not rows:
        return {}
    slots: dict[str, list[int]] = {}
    for rank, (_pos, _cpos, idx) in enumerate(rows, 1):
        slots.setdefault(classes[idx], []).append(rank)
    out = {}
    for cls, ranks in slots.items():
        mine = sorted((r for r in rows if classes[r[2]] == cls), key=lambda r: (r[1], r[0], r[2]))
        for rank, (_pos, _cpos, idx) in zip(ranks, mine):
            out[idx] = rank
    return out


def class_speeds(drivers: list[dict], names: dict[int, str] | None = None) -> dict:
    """{"class_rel_speed": {class: CarClassRelSpeed}, "class_est_lap_s": {class: CarClassEstLapTime}}.
    `names`: car index -> the class shown (class_names); without it each car's class_name."""
    rel, est = {}, {}
    for d in drivers:
        if d.get("CarIsPaceCar") in (1, "1") or d.get("IsSpectator") in (1, "1"):
            continue
        idx = _int(d.get("CarIdx"), -1)
        cls = names[idx] if names and idx in names else class_name(
            str(d.get("CarClassShortName") or ""), str(d.get("CarScreenName") or ""), d.get("CarClassID"))
        r, e = _num(d.get("CarClassRelSpeed")), _num(d.get("CarClassEstLapTime"))
        if r and r > 0:
            rel.setdefault(cls, r)
        if e and e > 0:
            est.setdefault(cls, e)
    return {"class_rel_speed": rel, "class_est_lap_s": est}


def est_fraction(est_s, class_lap_s, lap_frac: float, in_world: bool = True) -> float | None:
    """The share of the lap's time a car has used to reach where it is (CarSnap.est_frac): its
    CarIdxEstTime over its class's CarClassEstLapTime, 0..1. None when it does not fit: no class lap,
    not in the world, a figure below 0 or more than a twentieth over the class lap, or further than
    EST_FRAC_SLACK from the car's lap distance (the two disagree for an update across the line)."""
    est, lap = _num(est_s), _num(class_lap_s)
    if not in_world or est is None or not lap or lap <= 0 or est < 0 or est > lap * 1.05:
        return None
    frac = min(0.9999, est / lap)
    if abs(frac - lap_frac) > EST_FRAC_SLACK:
        return None
    return round(frac, 5)


# Variables the reader cannot work without. Everything else is optional: a variable
# a build does not publish reads as None and the value it feeds is left out.
REQUIRED_VARS = ("SessionTime", "SessionNum", "SessionState", "SessionFlags", "PlayerCarIdx",
                 "FuelLevel", "CarIdxLapCompleted", "CarIdxLapDistPct", "CarIdxTrackSurface")
SECTIONS = ("WeekendInfo", "SessionInfo", "DriverInfo", "SplitTimeInfo",
            "QualifyResultsInfo")                  # the rest is not read (the grid: grid_order)
WHEELS = ("LF", "RF", "LR", "RR")            # iRacing's order = front left, front right, rear left, rear right

WAITING = "Waiting for iRacing. Start it, then join a session."
NO_SESSION = "iRacing is running. Waiting for a session to load."
NO_CAR = "Session found. Waiting for your car to join it."
REPLAY = "Replay playing. Waiting for live driving."
STALLED = "iRacing has stopped sending data. Waiting for it to start again."

# Class names as iRacing shows them (CarClassShortName, lower case, without a trailing
# " class") -> the names the screen has colours for. iRacing's own names are kept (GTP,
# GT3), because those are what an iRacing driver knows; the page colours them like the
# Le Mans Ultimate classes they match. Anything else is shown as iRacing names it.
CLASS_NAMES = {"gtp": "GTP", "lmdh": "GTP", "hypercar": "GTP", "lmp2": "LMP2", "lmp3": "LMP3",
               "gt3": "GT3", "gtd": "GT3", "gte": "GTE", "gtlm": "GTE", "gt4": "GT4", "tcr": "TCR"}

# iRacing sends the odd wild speed (CrewChief V4: "we get some wild speed data occasionally (>400m/s)");
# a speed outside these, in m/s, is not possible and is never used (CrewChief's own limits).
SPEED_MAX_MS = 110.0
SPEED_MIN_MS = -20.0

# The player's car past the telemetry arrays (iRacing sends 64 cars unless irsdkLogAllCar is set).
PAST_ARRAYS = ("Your car is not in iRacing's telemetry: this session has more cars than the {n} iRacing "
               "sends to apps. Close iRacing, then in Documents\\iRacing\\app.ini under [Misc] set "
               "irsdkLogAllCar=1, and start iRacing again.")

LAP_TIME_WAIT_S = 3.0        # how long the game's own lap time may lag the lap count
SPEED_SPAN_S = 0.5           # other cars' speed is worked out over about this much time
WHITE_AT_LINE_FRAC = 0.9     # the white flag first seen with the leader this far round: at the line (the lap after)
GREEN_SETTLE_S = 15.0        # after the green flag the start is still running (as LmuSource)
OFF_CAR_S = 1.0              # IsOnTrack false this long with the player's car in the world: someone else drives it
MAP_MIN_SPEED = 17.0         # m/s: slower than this the player is not on a lap worth mapping
# A lap for the map must begin this long after the player was last on pit road, and a finished lap waits
# this long before it is drawn (dropped if the player goes onto pit road meanwhile): so a pit exit or
# entry road that crosses the line is never drawn (as LmuSource).
MAP_PIT_MARGIN_S = 20.0
OUTLINE_V = 2                # saved with a map drawn this way; a saved map without it is drawn again
EARTH_R = 6371000.0


# -- the session text (YAML) ------------------------------------------------------

_CP1252_HOLES = bytes.maketrans(b"\x81\x8d\x8f\x90\x9d", b"     ")


def decode_session_info(raw: bytes) -> str:
    """The session text as a string. UTF-8 when the sim says so at the top, else Windows-1252
    (with the five bytes that code page has no letter for read as spaces, as pyirsdk does)."""
    raw = raw.split(b"\0", 1)[0]
    if raw.startswith(b"---\nWeekendInfo:\n Encoding: UTF8"):
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            pass
    return raw.translate(_CP1252_HOLES).decode("cp1252", "replace")


def parse_session_info(text: str, sections=None) -> dict:
    """Read iRacing's session text into dicts, lists and strings.

    Only the part of YAML iRacing writes: keys, nested maps, lists of maps (or of
    plain values), plain values. Every value stays a string (see _num for numbers).
    What it tolerates, because iRacing writes it:
    - a value runs from after the first ": " to the end of the line, so values may hold
      ':', '#', apostrophes and backslashes ("TimeOfDay: 8:13 am", "Sean O'Brien");
      '#' never starts a comment;
    - a value in double quotes loses the outer pair only (no escapes are processed);
    - indents of 1, 2 or 3 spaces, list dashes at the same column as their key;
    - "Key:" with nothing after it is "" unless lines below it belong to it;
    - "---" and "..." lines and blank lines are skipped.
    `sections`: top-level keys to read; the others are skipped (the car setup is long).
    """
    root: dict = {}
    stack: list = [(-1, root)]              # (column, dict or list) from the outside in
    pending = None                           # (column, dict, key) of a key with nothing after it
    skipping = False
    for line in text.split("\n"):
        body = line.rstrip("\r")
        s = body.lstrip(" ")
        if not s.strip() or (s.rstrip() in ("---", "...") and len(body) == len(s)):
            continue
        col = len(body) - len(s)
        s = s.rstrip()
        if col == 0:
            stack, pending = [(-1, root)], None
            skipping = sections is not None and s.split(":", 1)[0].strip() not in sections
        if skipping:
            continue
        if s == "-" or s.startswith("- "):  # a list item
            rest = s[1:].lstrip(" ")
            item_col = col + len(s) - len(rest)
            if pending and col >= pending[0]:
                items: list = []
                pending[1][pending[2]] = items
                stack.append((col, items))
            pending = None
            while len(stack) > 1 and (stack[-1][0] > col or (isinstance(stack[-1][1], dict) and stack[-1][0] >= col)):
                stack.pop()
            items = stack[-1][1]
            if not isinstance(items, list):
                continue                     # a dash with no list to belong to: skip it
            kv = _split(rest)
            if kv is None:
                items.append(_scalar(rest) if rest else "")
                continue
            item: dict = {}
            items.append(item)
            stack.append((item_col, item))
            pending = _put(item, kv, item_col)
            continue
        kv = _split(s)
        if kv is None:
            continue                         # a stray line of text: nothing to hang it on
        if pending and col > pending[0]:     # the first line inside a key that had nothing after it
            child: dict = {}
            pending[1][pending[2]] = child
            stack.append((col, child))
        pending = None
        while len(stack) > 1 and (stack[-1][0] > col or (isinstance(stack[-1][1], list) and stack[-1][0] >= col)):
            stack.pop()
        target = stack[-1][1]
        if isinstance(target, dict):
            pending = _put(target, kv, col)
    return root


def _split(s: str):
    i = s.find(": ")
    if i > 0:
        return s[:i].strip(), s[i + 2:].strip()
    if s.endswith(":") and len(s) > 1:
        return s[:-1].strip(), ""
    return None


def _put(target: dict, kv: tuple[str, str], col: int):
    key, value = kv
    target[key] = _scalar(value)
    return (col, target, key) if value == "" else None


def _scalar(v: str) -> str:
    if len(v) >= 2 and v[0] == v[-1] == '"':
        return v[1:-1]
    if len(v) >= 2 and v[0] == v[-1] == "'":
        return v[1:-1].replace("''", "'")
    return v


def _num(v, default=None):
    """The number at the start of a session-text value: "5.43 km" -> 5.43, "unlimited" -> default."""
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else default
    if not isinstance(v, str) or not v.strip():
        return default
    token = v.strip().split(" ", 1)[0]
    try:
        x = float(token)
    except ValueError:
        try:
            x = float(int(token, 0))         # "0xffffff"
        except ValueError:
            return default
    return x if math.isfinite(x) else default


def _int(v, default=None):
    x = _num(v)
    return default if x is None else int(x)


def _flag(v) -> bool:
    return bool(_int(v, 0))


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _list(v) -> list:
    return v if isinstance(v, list) else []


def class_name(short: str, screen: str = "", class_id=None) -> str:
    """The class to show: iRacing's short class name, mapped where the page has a colour for it.

    The short name is often empty in AI and hosted sessions; then a class named in the
    car's own name ("Porsche 911 GT3 R"), then "Class <id>".
    """
    raw = (short or "").strip()
    key = raw.lower()
    if key.endswith(" class"):
        key = key[:-6].strip()
    if key in CLASS_NAMES:
        return CLASS_NAMES[key]
    if raw:
        return raw
    words = (screen or "").lower().replace("-", " ").split()
    for word in words:
        if word in CLASS_NAMES:
            return CLASS_NAMES[word]
    return f"Class {class_id}" if class_id not in (None, "") else "Unknown"


def _racing_drivers(drivers: list[dict], pace_idx=None) -> list[dict]:
    """The drivers that are cars in the session: not the pace car, not a spectator."""
    return [d for d in drivers if isinstance(d, dict) and not _flag(d.get("CarIsPaceCar"))
            and not _flag(d.get("IsSpectator")) and (pace_idx is None or _int(d.get("CarIdx"), -1) != pace_idx)]


def class_names(drivers: list[dict], player_idx=None, num_classes=None, pace_idx=None) -> dict[int, str]:
    """Car index -> the class shown, one name per class (CarClassID), as CrewChief V4 keys its classes.

    class_name decided per car splits a class whose short name is empty when one of its cars has a
    class word in its name and another has none ("Porsche 911 GT3 R" GT3, "Chevrolet Corvette Z06
    GT3.R" not), and merges two classes whose short names map alike (GTD and GT3). So each CarClassID
    is named once: the first short name one of its cars has (CLASS_NAMES), else a class word in one of
    its cars' names, else "Class <id>". Two class IDs that come to the same name: the player's class
    (else the lower ID) keeps it, the next takes its own short name as iRacing gives it if that is
    another name, else "Class <id>". WeekendInfo NumCarClasses 1: one class, every car the player's
    (CrewChief's single-class rule). A car with no CarClassID is named on its own (class_name)."""
    cars = _racing_drivers(drivers, pace_idx)
    groups: dict[int, list[dict]] = {}
    for d in cars:
        cid = _int(d.get("CarClassID"))
        if cid is not None:
            groups.setdefault(cid, []).append(d)
    named: dict[int, str] = {}
    for cid, members in groups.items():
        members = sorted(members, key=lambda d: _int(d.get("CarIdx"), 0))
        short = next((str(d.get("CarClassShortName") or "").strip() for d in members
                      if str(d.get("CarClassShortName") or "").strip()), "")
        name = class_name(short, "", cid) if short else ""
        if not name:
            for d in members:
                guess = class_name("", str(d.get("CarScreenName") or ""), None)
                if guess != "Unknown":
                    name = guess
                    break
        named[cid] = name or f"Class {cid}"
    mine = next((_int(d.get("CarClassID")) for d in cars if _int(d.get("CarIdx"), -1) == player_idx), None)
    taken: dict[str, int] = {}
    for cid in sorted(named, key=lambda k: (k != mine, k)):
        name = named[cid]
        if name in taken:
            raw = next((str(d.get("CarClassShortName") or "").strip() for d in groups[cid]
                        if str(d.get("CarClassShortName") or "").strip()), "")
            key = raw.lower()[:-6].strip() if raw.lower().endswith(" class") else raw.lower()
            name = raw if (raw and key != name.lower() and raw not in taken
                           and raw not in named.values()) else f"Class {cid}"
        named[cid] = name
        taken[name] = cid
    single = _int(num_classes) == 1 and mine in named
    out = {}
    for d in cars:
        idx, cid = _int(d.get("CarIdx"), -1), _int(d.get("CarClassID"))
        if single:
            out[idx] = named[mine]
        elif cid in named:
            out[idx] = named[cid]
        else:
            out[idx] = class_name(str(d.get("CarClassShortName") or ""), str(d.get("CarScreenName") or ""), None)
    return out


def plausible_speed(v) -> bool:
    """A speed (m/s) that can be real: finite and within CrewChief V4's limits (SPEED_MIN_MS to
    SPEED_MAX_MS). iRacing sends the odd wild figure (over 400 m/s)."""
    return v is not None and isinstance(v, (int, float)) and math.isfinite(v) and SPEED_MIN_MS <= v <= SPEED_MAX_MS


def driver_ident(d: dict) -> tuple[str, str, str]:
    """Who has a car slot: its CarNumber, UserID and CarPath (else CarID). A change at the same CarIdx
    outside a team race is a different car (CrewChief V4 rebuilds its opponent on it). Compared only."""
    return (str(d.get("CarNumber") or "").strip(), str(d.get("UserID") or "").strip(),
            str(d.get("CarPath") or d.get("CarID") or "").strip())


def new_driver(was: tuple | None, now: tuple) -> bool:
    """A different car in the slot (driver_ident then and now): one of the three changed. A field
    missing from either (an empty one) is not known, so it is no change: a session text that leaves
    one out for an update does not throw the car's record away."""
    return was is not None and any(a and b and a != b for a, b in zip(was, now))


def track_name(weekend: dict) -> str:
    """The track as the driver knows it, with the layout: kept the same between sessions,
    because the log folder and the saved map are named after it."""
    name = str(weekend.get("TrackDisplayName") or weekend.get("TrackName") or "").strip()
    config = str(weekend.get("TrackConfigName") or "").strip()
    return f"{name} {config}".strip() if config and config.lower() not in name.lower() else name


def track_length_m(weekend: dict) -> float | None:
    """ "5.43 km" -> 5430.0 (iRacing writes km; miles too, to be safe)."""
    text = str(weekend.get("TrackLength") or "").strip().lower()
    x = _num(text)
    if not x or x <= 0:
        return None
    if text.endswith(" mi"):
        return x * 1609.344
    return x if text.endswith(" m") else x * 1000.0


def sector_ends(info: dict) -> list[float] | None:
    """Where sectors 1 and 2 end, from SplitTimeInfo: with three splits, the start of the
    second and third; with more, the two split points nearest a third and two thirds."""
    starts = sorted({s for s in (_num(_dict(x).get("SectorStartPct"))
                                 for x in _list(_dict(info.get("SplitTimeInfo")).get("Sectors")))
                     if s is not None and 0.0 < s < 1.0})
    if len(starts) < 2:
        return None
    if len(starts) == 2:
        return [round(starts[0], 4), round(starts[1], 4)]
    a = min(starts, key=lambda s: abs(s - 1 / 3))
    b = min((s for s in starts if s > a), key=lambda s: abs(s - 2 / 3), default=None)
    return None if b is None else [round(a, 4), round(b, 4)]


# -- reading the mapping -----------------------------------------------------------

class _Mbi(Structure):                       # MEMORY_BASIC_INFORMATION
    _fields_ = [("BaseAddress", c_void_p), ("AllocationBase", c_void_p), ("AllocationProtect", c_ulong),
                ("PartitionId", c_ushort), ("RegionSize", c_size_t), ("State", c_ulong),
                ("Protect", c_ulong), ("Type", c_ulong)]


_FILE_MAP_READ = 0x0004
_k32 = None


def _api():
    global _k32
    if _k32 is None:
        if sys.platform != "win32":
            raise SourceNotReady("The iRacing reader only works on Windows, on the PC running iRacing.")
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenFileMappingW.restype = c_void_p
        k32.OpenFileMappingW.argtypes = [c_ulong, ctypes.c_int, ctypes.c_wchar_p]
        k32.MapViewOfFile.restype = c_void_p
        k32.MapViewOfFile.argtypes = [c_void_p, c_ulong, c_ulong, c_ulong, c_size_t]
        k32.UnmapViewOfFile.argtypes = [c_void_p]
        k32.CloseHandle.argtypes = [c_void_p]
        k32.VirtualQuery.restype = c_size_t
        k32.VirtualQuery.argtypes = [c_void_p, ctypes.POINTER(_Mbi), c_size_t]
        _k32 = k32
    return _k32


def layout_error(detail: str) -> SourceNotReady:
    return SourceNotReady(
        f"iRacing's shared memory does not have the layout this reader expects ({detail}). An iRacing "
        "update has probably changed it: iracing_source.py needs updating from the iRacing SDK.")


class _View:
    """A read-only look at the mapping for one poll. Closed again straight after, so the reader
    never keeps a closed sim's memory alive."""

    def __init__(self, name: str):
        self.k32 = k32 = _api()
        self.handle = k32.OpenFileMappingW(_FILE_MAP_READ, 0, name)
        if not self.handle:
            raise SourceNotReady(WAITING)
        self.addr = k32.MapViewOfFile(self.handle, _FILE_MAP_READ, 0, 0, 0)
        if not self.addr:
            k32.CloseHandle(self.handle)
            raise SourceNotReady(f"Could not read iRacing's shared memory (Windows error {ctypes.get_last_error()}).")
        mbi = _Mbi()
        k32.VirtualQuery(self.addr, ctypes.byref(mbi), sizeof(mbi))
        self.size = mbi.RegionSize

    def read(self, offset: int, n: int) -> bytes:
        if offset < 0 or n < 0 or offset + n > self.size:
            raise layout_error(f"{n} bytes at {offset} lie outside the {self.size}-byte mapping")
        return ctypes.string_at(self.addr + offset, n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.k32.UnmapViewOfFile(self.addr)
        self.k32.CloseHandle(self.handle)


@dataclass
class Var:
    name: str
    type: int
    offset: int
    count: int
    unit: str


class Telemetry:
    """One telemetry row, looked up by variable name. A variable the sim does not publish is None;
    an array (count > 1) comes back as a tuple, a text variable as a string."""

    def __init__(self, row: bytes, variables: dict[str, Var]):
        self.row, self.vars = row, variables
        self._cache: dict = {}

    def has(self, name: str) -> bool:
        return name in self.vars

    def get(self, name: str, default=None):
        if name in self._cache:
            return self._cache[name]
        var = self.vars.get(name)
        if var is None:
            return default
        code, _size = VAR_TYPES[var.type]
        if var.type == 0:
            value = self.row[var.offset:var.offset + var.count].split(b"\0", 1)[0].decode("latin-1")
        elif var.count == 1:
            value = struct.unpack_from("<" + code, self.row, var.offset)[0]
        else:
            value = struct.unpack_from(f"<{var.count}{code}", self.row, var.offset)
        self._cache[name] = value
        return value

    def array(self, name: str, n: int, default) -> list:
        value = self.get(name)
        if not isinstance(value, tuple):
            return [default] * n
        return list(value[:n]) + [default] * (n - len(value))


@dataclass
class Frame:
    """What one read of the mapping gives."""
    tick: int
    tick_rate: int
    values: Telemetry
    info: dict
    info_update: int
    size: int


class _Busy(Exception):
    """The sim rewrote every row while it was being copied: try again next poll."""


class IrsdkMemory:
    """Reads the mapping: the header, the variable list, the newest complete row and the session text.

    The variable list and the session text are kept between polls; the list is read again
    when its size or place changes, the text when its counter changes.
    """

    def __init__(self, map_name: str = MAP_NAME):
        self.map_name = map_name
        self.vars: dict[str, Var] = {}
        self.info: dict = {}
        self.info_text = ""
        self._var_key = None
        self._info_update: int | None = None

    def forget(self) -> None:
        """Read the variable list and the session text afresh (the sim restarted)."""
        self._var_key = self._info_update = None

    def connected(self) -> bool:
        try:
            with _View(self.map_name) as view:
                return bool(struct.unpack("<ii", view.read(0, 8))[1] & STATUS_CONNECTED)
        except SourceNotReady:
            return False

    def read(self) -> Frame:
        with _View(self.map_name) as view:
            if view.size < HEADER_BYTES:
                raise layout_error(f"the mapping is only {view.size} bytes")
            head = view.read(0, HEADER_BYTES)
            (ver, status, tick_rate, info_update, info_len, info_off, num_vars, var_off, num_buf,
             buf_len) = struct.unpack_from("<10i", head)
            if not status & STATUS_CONNECTED:
                raise SourceNotReady(WAITING)
            if ver != SDK_VERSION:
                raise layout_error(f"SDK version {ver}, this reader knows version {SDK_VERSION}")
            if not (0 < num_vars <= 100000 and 1 <= num_buf <= MAX_BUFS and 0 < buf_len
                    and var_off >= HEADER_BYTES and var_off + num_vars * VAR_HEADER_BYTES <= view.size
                    and info_off >= HEADER_BYTES and 0 <= info_len and info_off + info_len <= view.size):
                raise layout_error(f"header says {num_vars} variables at {var_off}, {num_buf} rows of "
                                   f"{buf_len} bytes, session text {info_len} bytes at {info_off}")
            bufs = [struct.unpack_from("<iii", head, 48 + 16 * i) for i in range(num_buf)]
            for _tick, off, _begin in bufs:
                if off < HEADER_BYTES or off + buf_len > view.size:
                    raise layout_error(f"a row at {off} runs past the end of the mapping")
            key = (num_vars, var_off, buf_len)
            if key != self._var_key:
                self.vars = self._read_vars(view, num_vars, var_off, buf_len)
                self._var_key = key
            row, tick = self._latest(view, bufs, buf_len)
            if info_update != self._info_update:
                self._read_info(view, info_off, info_len, info_update)
            return Frame(tick=tick, tick_rate=tick_rate, values=Telemetry(row, self.vars), info=self.info,
                         info_update=info_update, size=view.size)

    @staticmethod
    def _read_vars(view: _View, n: int, offset: int, buf_len: int) -> dict[str, Var]:
        raw = view.read(offset, n * VAR_HEADER_BYTES)
        out = {}
        for i in range(n):
            vtype, voff, count, _as_time, name, _desc, unit = struct.unpack_from(
                "<iii?3x32s64s32s", raw, i * VAR_HEADER_BYTES)
            name = name.split(b"\0", 1)[0].decode("latin-1")
            if vtype not in VAR_TYPES or count < 1 or voff < 0 or voff + VAR_TYPES[vtype][1] * count > buf_len:
                raise layout_error(f"variable {i} ({name!r}) has type {vtype}, {count} values at {voff} "
                                   f"in a {buf_len}-byte row")
            out[name] = Var(name, vtype, voff, count, unit.split(b"\0", 1)[0].decode("latin-1"))
        missing = [r for r in REQUIRED_VARS if r not in out]
        if missing:
            raise layout_error(f"no {', '.join(missing)}")
        return out

    def _latest(self, view: _View, bufs: list, buf_len: int) -> tuple[bytes, int]:
        """The newest complete row, copied while the sim did not touch it.

        The row is copied, then its tick read again: if the sim started rewriting it in the
        meantime (the tick, or the newer SDK's tick-being-written, moved), the copy is thrown
        away. Two tries on the newest row, as the SDK's own reader does, then the one before it.
        """
        order = sorted(range(len(bufs)), key=lambda i: bufs[i][0], reverse=True)
        for i in order[:2]:
            for _ in range(2):
                t0, off, begin0 = struct.unpack("<iii", view.read(48 + 16 * i, 12))
                row = self._copy(view, off, buf_len)
                t1, _off, begin1 = struct.unpack("<iii", view.read(48 + 16 * i, 12))
                if t1 == t0 and begin0 in (0, t0) and begin1 in (0, t0):
                    return row, t0
        raise _Busy()

    @staticmethod
    def _copy(view: _View, offset: int, n: int) -> bytes:
        return view.read(offset, n)

    def _read_info(self, view: _View, offset: int, length: int, update: int) -> None:
        for _ in range(3):
            raw = view.read(offset, length)
            again = struct.unpack("<i", view.read(12, 4))[0]
            if again == update:
                break
            update = again                   # rewritten while copied: copy it again
        else:
            return                           # keep the last good text; try again next poll
        self.info_text = decode_session_info(raw)
        self.info = parse_session_info(self.info_text, SECTIONS)
        self._info_update = update


# -- the track map -------------------------------------------------------------------

def _slug(name: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else "-" for ch in name).strip("-") or "unknown-track"


class _Outline:
    """The track map: one clean lap of the player's car, closed at the line, saved per track.

    The saved file is the same as Le Mans Ultimate's (name, length_m, sector_ends, outline
    rows of [x, y, lap_frac], "outline_v"), so the folder of maps works the same way. A saved map
    without the OUTLINE_V mark is shown meanwhile and drawn again from the next clean lap.
    """

    def __init__(self, name: str, length_m: float, cache_dir: Path | None):
        self.name, self.length = name, length_m
        self.n = max(120, min(900, round(length_m / 12.0)))
        self.rows: list[list[float]] = []
        self.complete = False
        self.redrawing = False                   # an old map is shown until a clean lap replaces it
        self.rev = 0
        self.sector_ends: list[float] | None = None
        self._fracs: list[float] = []
        # "iracing-" keeps these apart from Le Mans Ultimate's maps of a track with the same name.
        self._file = cache_dir / f"iracing-{_slug(name)}.json" if cache_dir else None
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
            rows = data["outline"]
            if abs(data["length_m"] - self.length) > 0.01 * self.length or len(rows) < 50:
                return
            self._set([[float(r[0]), float(r[1]), float(r[2])] for r in rows])
            ends = data.get("sector_ends")
            if ends and len(ends) == 2:
                self.sector_ends = [float(ends[0]), float(ends[1])]
            self.redrawing = data.get("outline_v") != OUTLINE_V
        except (AttributeError, OSError, ValueError, KeyError, TypeError, IndexError):
            pass                                  # no saved map for this track yet

    def _set(self, rows: list[list[float]]) -> None:
        self.rows = sorted(rows, key=lambda r: r[2])
        self._fracs = [r[2] for r in self.rows]
        self.complete = True
        self.rev += 1

    def from_lap(self, samples: list[tuple[float, float, float]]) -> bool:
        """Make the map from one lap of (lap fraction, x, y), from the line (0.0) to the line (1.0).

        Dead reckoning drifts, so the lap does not quite end where it began: the gap is
        shared out along the lap (none at the start, all of it at the end). A gap of more
        than a tenth of the lap means the sums were wrong (a reset, a wrong reading of the
        heading): that lap is not used.
        """
        if ((self.complete and not self.redrawing) or len(samples) < 20 or samples[0][0] != 0.0
                or samples[-1][0] != 1.0):
            return False
        x0, y0 = samples[0][1], samples[0][2]
        ex, ey = samples[-1][1] - x0, samples[-1][2] - y0
        if math.hypot(ex, ey) > 0.1 * self.length:
            return False
        fixed = [(f, x - x0 - ex * f, y - y0 - ey * f) for f, x, y in samples]
        fracs = [p[0] for p in fixed]
        rows = []
        for i in range(self.n):
            f = i / self.n
            j = min(len(fixed) - 2, max(0, bisect.bisect_right(fracs, f) - 1))
            (fa, xa, ya), (fb, xb, yb) = fixed[j], fixed[j + 1]
            u = 0.0 if fb <= fa else (f - fa) / (fb - fa)
            rows.append([round(xa + (xb - xa) * u, 1), round(ya + (yb - ya) * u, 1), round(f, 4)])
        self.redrawing = False
        self._set(rows)
        self.save()
        return True

    def point(self, frac: float) -> tuple[float, float]:
        """Where on the map a car at this lap fraction is: (0, 0) until there is a map."""
        if not self.rows:
            return 0.0, 0.0
        frac %= 1.0
        j = bisect.bisect_right(self._fracs, frac) - 1
        a = self.rows[j]                          # j = -1: before the first row, from the last one
        b = self.rows[(j + 1) % len(self.rows)]
        fa, fb = a[2], b[2]
        span = (fb - fa) % 1.0 or 1.0
        u = ((frac - fa) % 1.0) / span
        return a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u

    def save(self) -> None:
        if not self._file or not self.complete:
            return
        # Merged into the file: the track's pit lane, measured from the player's stops, is kept in it
        # too (stoptime.py). An old map still to be drawn again keeps no mark.
        from .stoptime import merge_write
        data = {"name": self.name, "length_m": round(self.length, 1),
                "sector_ends": self.sector_ends, "outline": self.rows}
        if not self.redrawing:
            data["outline_v"] = OUTLINE_V
        merge_write(self._file, data)


class _LapRecorder:
    """Follows the player's car and hands back one whole clean lap of (lap fraction, x, y).

    Position comes from Lat/Lon when the sim publishes them (metres east and north of the
    first point seen), else from dead reckoning: each step is the distance run (LapDist)
    in the direction the car faces (YawNorth, taken as the compass heading: 0 = north,
    pi/2 = east; NOT YET CHECKED live, so a mirrored map means this sign is wrong).
    Anything unclean (pit lane, off track, slow, a reset) throws the lap away.
    """
    HEADING_SIGN = 1.0

    def __init__(self, length_m: float):
        self.length = length_m
        self.x = self.y = 0.0
        self._prev = None
        self._lap: list | None = None
        self._origin = None
        self._began: float | None = None         # session time the lap in progress began
        self.done_began: float | None = None     # ... and the lap last handed back

    def feed(self, frac: float, dist_m: float | None, heading: float | None, latlon, clean: bool,
             t: float | None = None):
        if not clean or (latlon is None and heading is None):
            self._prev = self._lap = None
            return None
        prev, self._prev = self._prev, (frac, dist_m, heading)
        if latlon is not None:
            lat, lon = latlon
            if self._origin is None:
                self._origin = (lat, lon)
            lat0, lon0 = self._origin
            x = EARTH_R * math.radians(lon - lon0) * math.cos(math.radians(lat0))
            y = EARTH_R * math.radians(lat - lat0)
        if prev is None:
            if latlon is not None:
                self.x, self.y = x, y
            return None
        pf, pd, ph = prev
        crossed = pf > 0.9 and frac < 0.1
        step = (1.0 - pf + frac) if crossed else frac - pf
        if step < -0.001 or step > 0.05:     # went back, or jumped: a reset or a gap in the data
            self._lap = None
            if latlon is not None:
                self.x, self.y = x, y
            return None
        if latlon is None:
            if dist_m is not None and pd is not None and not crossed and 0 <= dist_m - pd:
                ds = dist_m - pd
            else:
                ds = max(0.0, step) * self.length
            h = math.atan2(math.sin(heading) + math.sin(ph), math.cos(heading) + math.cos(ph))
            x = self.x + ds * math.sin(self.HEADING_SIGN * h)
            y = self.y + ds * math.cos(self.HEADING_SIGN * h)
        px, py = self.x, self.y
        self.x, self.y = x, y
        if not crossed:
            if self._lap is not None and frac > self._lap[-1][0]:
                self._lap.append((frac, x, y))
            return None
        u = (1.0 - pf) / step if step > 0 else 1.0
        xc, yc = px + (x - px) * u, py + (y - py) * u
        done = None
        if self._lap is not None:
            self._lap.append((1.0, xc, yc))
            done, self.done_began = self._lap, self._began
        self._lap = [(0.0, xc, yc)] + ([(frac, x, y)] if frac > 0 else [])
        self._began = t
        return done


# -- the source ----------------------------------------------------------------------

class _Car:
    """What the reader remembers about one car between polls."""

    def __init__(self):
        self.seen = False                    # been in the world this session
        self.started = False                 # crossed the line, or set off from the grid
        self.laps = 0
        self.frac = 0.0
        self.prev: tuple[float, float] | None = None     # (session time, lap fraction) last poll
        self.samples: deque = deque()        # (session time, laps + fraction) for the speed
        self.speed = 0.0
        self.on_pit_road = True              # so leaving the garage is not counted as a stop
        self.pit_stops = 0
        self.lap_start: float | None = None  # session time the lap in progress began
        self.timed = False                   # the lap in progress began at a crossing seen whole
        self.own_last: float | None = None   # the reader's own time for the last lap
        self.pending: tuple | None = None    # (game's lap time before the crossing, wait until)
        self.splits: list[float | None] = [None, None]   # when the player passed the split points
        self.last_split: tuple[float, float] | None = None
        self.wrap_at: float | None = None    # when the car went over the line before its lap count went up
        self.early = False                   # the lap count went up, the lap distance has not wrapped yet
        self.off_run = 0                     # updates in a row seen off the track
        self.off_lap = False                 # off the track on the lap in progress (it does not count for pace)
        self.last_off: bool | None = None    # the lap completed last: False = it was off (None: not known)
        self.inc_lap = False                 # the player: a 1x on the lap in progress (it does not count for pace)
        self.last_inc: bool | None = None    # ... the lap completed last: False = a 1x on it (None: not known)
        self.pit_lap = False                 # the player: in the pit lane or out of the world on the lap in progress
        self.line_at: float | None = None    # the player: session time of the last crossing of the line
        self.dropped: list[float] = []       # the player: lap times of laps marked not counted (for the best lap)
        self.own_best: float | None = None   # the player: the quickest lap seen not marked (for the best lap)
        self.good_best: float | None = None  # the player: the game's best lap last seen that was not a marked lap
        self.ident: tuple | None = None      # who has the slot (driver_ident): a change outside a team race is a new car


class IracingSource:
    """Live iRacing data in the shape the rest of the app expects."""

    def __init__(self, cache_dir: str | Path | None = "tracks", map_name: str = MAP_NAME,
                 stale_after_s: float = 30.0):
        self.memory = IrsdkMemory(map_name)
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.stale_after_s = stale_after_s
        self.session_id: tuple | None = None     # changes with the session, track, car or a restart
        self.outline_rev = 0                     # changes when the map or the sector ends change
        self._restarts = 0
        self._outline: _Outline | None = None
        self._recorder: _LapRecorder | None = None
        self._ends_rev = 0
        self._last_snap: Snapshot | None = None
        self._last_tick: int | None = None
        self._tick_at = time.monotonic()
        self._clock_lap = ClockLap()             # outside a race, the lap after the clock (per session)
        self._reset()

    def _reset(self) -> None:
        self._cars: dict[int, _Car] = {}
        self._last_time = -1.0
        self._max_time = -1.0
        self._green_at: float | None = None
        self._flag_laps: dict[int, int] | None = None   # laps each car had done when the chequered flag came out
        self._finished: list[int] = []           # cars over the line under the flag, in order
        self._order: list[int] = []
        self._fuel_seen = self._fuel_last = 0.0
        self._last_snap = None
        self._precip_pct = False                 # a Precipitation above 1 seen: this session runs 0..100
        self._map_pit_t: float | None = None     # session time the player was last on pit road
        self._map_held: tuple[float, list] | None = None   # (drawn from this time, a finished clean lap)
        self._stall = StallTyres()               # the tyres as measured in the pit stall (and changed there)
        self._off_since: float | None = None     # IsOnTrack false with the player's car in the world since then
        self._repair_held: dict | None = None    # the repair and incident figures as last read with the player driving
        self._inc_seen: int | None = None        # the player's incident points as last read driving (a 1x: _watch_incident)
        self._menu_fuel_held: dict | None = None # the pit menu's fuel as last read with the player driving
        self._grid_done = False                  # a race: the leader has started lap 1 (places from the road from then)
        self._white_end: int | None = None       # a race: the leader's laps at the flag, known from the white flag
        self._clock_end: float | None = None     # a race: when the clock runs out, fixed at the white flag or at 0
        self._clock_ran = False                  # a race: the clock seen running (above 0) once racing
        self._clock_proj: float | None = None    # a race: when the clock was to run out, as last read running
        self._clock_lap.reset()                  # outside a race: the lap after the clock (ClockLap)
        if self._recorder:
            self._recorder = _LapRecorder(self._recorder.length)

    # -- interface ----------------------------------------------------------
    def poll(self) -> Snapshot:
        try:
            frame = self.memory.read()
            if self._last_tick is not None and frame.tick < self._last_tick:
                self.memory.forget()             # the sim started again: read everything afresh
                frame = self.memory.read()
        except _Busy:
            if self._last_snap is None:
                raise SourceNotReady(WAITING)
            return self._last_snap
        now = time.monotonic()
        if frame.tick == self._last_tick and self._last_snap is not None:
            if now - self._tick_at > self.stale_after_s:
                raise SourceNotReady(STALLED)
            return self._last_snap               # no new row yet
        t = frame.values.get("SessionTime")
        if t is not None and not math.isfinite(t):
            # A row with a broken clock: treat it as no new row (the screen cannot show NaN).
            if self._last_snap is None:
                raise SourceNotReady(WAITING)
            if now - self._tick_at > self.stale_after_s:
                raise SourceNotReady(STALLED)
            return self._last_snap
        self._last_tick, self._tick_at = frame.tick, now
        try:
            snap = self._snapshot(frame)
        except SourceNotReady:
            self._last_snap = None               # never show an older snapshot as current after this
            raise
        self._last_snap = snap
        return snap

    def close(self) -> None:
        pass

    def track_outline(self) -> list[list[float]]:
        """[x, y, lap_frac] rows once a whole lap has been recorded (or loaded); [] until then."""
        return [list(r) for r in self._outline.rows] if self._outline else []

    def track_extra(self) -> dict:
        o = self._outline
        return {"complete": bool(o and o.complete), "sector_ends": o.sector_ends if o else None}

    # -- translation --------------------------------------------------------
    def _snapshot(self, frame: Frame) -> Snapshot:
        v, info = frame.values, frame.info
        weekend, dinfo = _dict(info.get("WeekendInfo")), _dict(info.get("DriverInfo"))
        if str(weekend.get("SimMode", "")).strip().lower() == "replay":
            raise SourceNotReady(REPLAY)         # a replay file from disk
        drivers = [d for d in _list(dinfo.get("Drivers")) if isinstance(d, dict)]
        t = float(v.get("SessionTime") or 0.0)
        if v.get("IsReplayPlaying") and t < self._max_time - 1.0:
            # The driver opened the replay: the values follow the replayed moment, not the race.
            raise SourceNotReady(REPLAY)
        track = track_name(weekend)
        length = track_length_m(weekend)
        if not length:
            dist, pct = v.get("LapDist"), v.get("LapDistPct")
            length = dist / pct if dist and pct and pct > 0.2 else None
            if length is not None and not (math.isfinite(length) and length > 0):
                length = None                    # a broken LapDist: no length yet
        if not drivers or not track or not length:
            raise SourceNotReady(NO_SESSION)
        player_id = _int(v.get("PlayerCarIdx"), _int(dinfo.get("DriverCarIdx"), -1))
        me = next((d for d in drivers if _int(d.get("CarIdx")) == player_id), None)
        if me is None or _flag(me.get("IsSpectator")):
            raise SourceNotReady(NO_CAR)
        n_cars = len(v.get("CarIdxLapCompleted") or ())
        if n_cars and player_id >= n_cars:
            # The player's car past the telemetry arrays (64 cars unless irsdkLogAllCar is set in app.ini,
            # as CrewChief V4 reads it): never in the telemetry, so say so and how to fix it (the app
            # never edits app.ini) instead of waiting for the car for good. NOT YET SEEN LIVE.
            raise SourceNotReady(PAST_ARRAYS.format(n=n_cars))

        session_num = _int(v.get("SessionNum"), 0)
        session = next((s for s in _list(_dict(info.get("SessionInfo")).get("Sessions"))
                        if isinstance(s, dict) and _int(s.get("SessionNum")) == session_num), {})
        outs = out_reasons(session)
        results = result_rows(session)
        key = (_int(weekend.get("SessionID"), 0), _int(weekend.get("SubSessionID"), 0), session_num,
               _int(v.get("SessionUniqueID"), 0), track, str(me.get("CarPath") or me.get("CarID") or ""),
               player_id)
        restarted = t < self._last_time - 5.0
        if self.session_id is None or self.session_id[0] != key or restarted:
            self._restarts += 1
            self.session_id = (key, self._restarts)
            self._reset()
            if self._outline is None or (self._outline.name, round(self._outline.length)) != (track, round(length)):
                self._outline = _Outline(track, length, self.cache_dir)
                self._recorder = _LapRecorder(length)
        t = max(t, self._last_time)              # a small step back in the clock: the time shown never goes back
        self._last_time, self._max_time = t, max(self._max_time, t)
        outline = self._outline
        ends = sector_ends(info) or outline.sector_ends
        if ends != outline.sector_ends:
            outline.sector_ends = ends
            self._ends_rev += 1
            outline.save()

        kind = str(session.get("SessionType") or session.get("SessionName") or "").lower()
        is_race = "race" in kind or "heat" in kind
        state = _int(v.get("SessionState"), 0)
        flags = _int(v.get("SessionFlags"), 0) & 0xFFFFFFFF
        if state >= STATE_RACING and self._green_at is None:
            self._green_at = t
        # The chequered flag (SessionState checkered or later, or the flag's bit). A race is finished
        # then (the leader has the flag). Practice, qualifying and warm-up are not yet: the lap the
        # player is on as the clock runs out still counts (ClockLap, below), as CrewChief V4 has it.
        ended = state >= STATE_CHECKERED or bool(flags & FLAG_CHECKERED)
        finished = ended and is_race

        n = len(v.get("CarIdxLapCompleted") or ())
        laps_raw = v.array("CarIdxLapCompleted", n, -1)
        pct_raw = v.array("CarIdxLapDistPct", n, -1.0)
        surface = v.array("CarIdxTrackSurface", n, SURF_NOT_IN_WORLD)
        pit_road = v.array("CarIdxOnPitRoad", n, False)
        position = v.array("CarIdxPosition", n, 0)
        last_raw = v.array("CarIdxLastLapTime", n, -1.0)
        best_raw = v.array("CarIdxBestLapTime", n, -1.0)
        est_raw = v.array("CarIdxEstTime", n, -1.0) if v.has("CarIdxEstTime") else None
        player_surface = _int(v.get("PlayerTrackSurface")) if v.has("PlayerTrackSurface") else None
        pace_idx = _int(dinfo.get("PaceCarIdx"), -1)
        team = _flag(weekend.get("TeamRacing"))
        tyre_names = self._tyre_names(dinfo)
        tyre_idx = v.array("CarIdxTireCompound", n, -1) if v.has("CarIdxTireCompound") else None
        my_model = str(me.get("CarPath") or me.get("CarID") or "")
        my_class = (me.get("CarClassID"), str(me.get("CarClassShortName") or ""))
        # One class per CarClassID (class_names): the class shown for every car, the grid's and the
        # traffic calls' classes too. NOT YET SEEN LIVE.
        classes = class_names(drivers, player_id, weekend.get("NumCarClasses"), pace_idx)
        # The player not driving the car now (see the notes at the top): a replay playing, or the car in
        # the world with IsOnTrack false (a team-mate's stint). The standings go on; nothing of the
        # player's own car (its fuel, tyres, repair, speed) is read as live, and the engineer takes no
        # sample from it and makes no driving call (model.not_driven).
        me_in_world = 0 <= player_id < n and surface[player_id] != SURF_NOT_IN_WORLD and pct_raw[player_id] >= 0.0
        away, hold = self._away(v, t, me_in_world, team)

        entries = []
        for d in drivers:
            idx = _int(d.get("CarIdx"), -1)
            if not 0 <= idx < n or idx == pace_idx or _flag(d.get("CarIsPaceCar")) or _flag(d.get("IsSpectator")):
                continue
            c = self._cars.get(idx)
            ident = driver_ident(d)
            if c is None or (not team and new_driver(c.ident, ident)):
                # A new car in the slot (outside a team race a driver change is a different car: its
                # CarNumber, UserID or CarPath changed, as CrewChief V4 rebuilds its opponent): a fresh
                # record, no stops, lap timing or speed carried over. NOT YET SEEN LIVE.
                if c is not None:
                    if idx in self._finished:
                        self._finished.remove(idx)
                    if self._flag_laps is not None:
                        self._flag_laps[idx] = max(0, _int(laps_raw[idx], 0))
                c = self._cars[idx] = _Car()
            # What is known of who has the slot: a field missing this update keeps the one known before.
            c.ident = ident if c.ident is None else tuple(b or a for a, b in zip(c.ident, ident))
            is_player = idx == player_id
            in_world = surface[idx] != SURF_NOT_IN_WORLD and pct_raw[idx] >= 0.0
            own = is_player and not hold         # the player's own telemetry is the car's (not while away)
            on_pit_road = bool(pit_road[idx]) or (own and bool(v.get("OnPitRoad")))
            speed = v.get("Speed") if own else None
            laps_before = c.laps
            self._follow(c, t, laps_raw[idx], pct_raw[idx], in_world, on_pit_road, last_raw[idx],
                         ends if is_player else None, length, speed)
            row = results.get(idx) if not is_race else None
            pos, best = position[idx], best_raw[idx]
            if row:
                # Outside a race: the place and the best lap from the session's results when the live
                # arrays have none (CrewChief's P and Q places), and for a car out of the player's world
                # its laps from them when the live count lags (CrewChief's LapsComplete).
                if pos <= 0:
                    pos = row["pos"]
                if not (best > 0 and math.isfinite(best)) and row["best"]:
                    best = row["best"]
                if not in_world:
                    c.laps = max(c.laps, laps_raw[idx], row["laps"])
            if not c.seen:
                # Never in the world this session: not in the race. Outside a race a car with a place
                # or a best lap is kept all the same, in the pits (Lone Qualify: the other cars are on
                # their own track; or in the garage since before the app began).
                if is_race or not (pos > 0 or (best > 0 and math.isfinite(best)) or row):
                    continue
            in_pit = not in_world or on_pit_road or surface[idx] == SURF_PIT_STALL
            surf = player_surface if own and player_surface is not None else surface[idx]
            self._watch_off(c, laps_before, surf, in_pit or not in_world,
                            OFF_TRACK_SEEN if is_player else OFF_TRACK_SEEN_OTHERS)
            if is_player:
                # A 1x (the incident points up by exactly 1: four wheels off) marks the lap in progress
                # as not counted, as CrewChief V4 has it; not on the out-lap, not before a race's green.
                self._watch_incident(c, laps_before, t, in_pit or not in_world, own,
                                     judged=not (is_race and state < STATE_RACING),
                                     points=_int(v.get("PlayerCarMyIncidentCount")) if own else None)
            entries.append((idx, d, c, in_pit, pos, best, row))
        mine = next((e for e in entries if e[0] == player_id), None)
        if mine is None:
            raise SourceNotReady(NO_CAR)

        if not is_race:
            # Outside a race the session is over for the player only once the lap in progress as the
            # clock ran out is finished at the line (or the car is in the pits, the driver not in it,
            # 10 minutes on), or at the cool-down, as CrewChief V4 reads it (ClockLap: the update
            # that crosses the line still counts the lap). A crossing on the very update the flag
            # comes out ends the lap there (the lap begun then does not count). NOT YET SEEN LIVE.
            finished, clock_lap = self._clock_lap.update(
                ended=ended, laps=self._cars[player_id].laps, finish_status=2 if state >= STATE_COOLDOWN else 0,
                in_pit=mine[3], live=away is None, et=t, line_ends=True)
            if state >= STATE_COOLDOWN and not finished:
                finished, clock_lap = True, None
        else:
            clock_lap = None
        if finished and is_race:
            self._note_finishers(entries)
        # The grid (QualifyResultsInfo, grid_order): the places of a race until the leader starts lap 1
        # (CarIdxLap 1 or more for a car in it, once racing; a build without CarIdxLap: the green), as
        # CrewChief V4 does, and after that the tie-break for cars level on the road. NOT YET SEEN LIVE.
        grid = grid_order(info, {e[0]: classes.get(e[0]) or class_name(
            str(e[1].get("CarClassShortName") or ""), str(e[1].get("CarScreenName") or ""), e[1].get("CarClassID"))
                                 for e in entries}) if is_race else {}
        if is_race and not self._grid_done and (state >= STATE_RACING or finished):
            lap_now = v.array("CarIdxLap", n, -1) if v.has("CarIdxLap") else None
            if lap_now is None or finished or any(_int(lap_now[e[0]], -1) >= 1 for e in entries):
                self._grid_done = True
        on_grid = is_race and bool(grid) and not self._grid_done
        place = self._places(entries, is_race and state >= STATE_RACING, grid, on_grid)
        cars: list[CarSnap] = []
        for idx, d, c, in_pit, _pos, best, row in entries:
            name = str(d.get("UserName") or "").strip()
            # For the stops (stopwatch.py): in its pit stall, out of the world (the garage, a tow), a key
            # for the driver now (a salted hash of the user name: a driver change in a team car; never
            # the name), and who drives it. iRacing gives no other car's fuel, tyres or damage.
            detail = {"in_stall": surface[idx] == SURF_PIT_STALL, "garage": surface[idx] == SURF_NOT_IN_WORLD,
                      # On the approach to the pit lane: slowing for it, never a slow car (hazards.py).
                      "approaching_pits": surface[idx] == SURF_APPROACHING_PITS,
                      "driver_key": driver_key(name),
                      "control": "player" if idx == player_id else "ai" if _flag(d.get("CarIsAI")) else "online"}
            if team and str(d.get("TeamName") or "").strip():
                name = str(d["TeamName"]).strip()
            x, y = outline.point(c.frac) if outline.complete else (0.0, 0.0)
            last = self._last_lap(c, last_raw[idx], t)
            if last is None and not c.seen and row:
                last = row["last"]               # never in the world here: the results' last lap
            sectors = None
            if c.last_split and last:
                s1, s2 = c.last_split
                if last - s1 - s2 > 0:
                    sectors = (s1, s2, last - s1 - s2)
            cur = None                           # sectors 1 and 2 of the lap in progress, as each is done
            if c.timed and c.lap_start is not None and c.splits[0] is not None:
                cur = (c.splits[0] - c.lap_start,)
                if c.splits[1] is not None:
                    cur += (c.splits[1] - c.splits[0],)
            lap_start = c.lap_start
            if lap_start is None and is_race and self._green_at is not None and c.laps == 0:
                lap_start = self._green_at       # the first lap of a race begins at the green flag
            compound = compound_from = None
            if tyre_idx is not None:
                compound = tyre_names.get(_int(tyre_idx[idx], -1))
                # The index is read through the player's own car's tyre list: right for cars of the
                # same model, a guess (dry first, Wet last) for other models in the player's class,
                # and no use at all for another class (a Hypercar's list is not a GT3's): those are
                # left without a compound, so it is worked out at their stops instead.
                same = str(d.get("CarPath") or d.get("CarID") or "") == my_model
                if compound and not same and (d.get("CarClassID"), str(d.get("CarClassShortName") or "")) != my_class:
                    compound = None
                if compound:
                    compound_from = "game" if same else "mapped"
            cars.append(CarSnap(
                id=idx, number=str(d.get("CarNumber") or idx).strip(), driver=name,
                cls=classes.get(idx) or class_name(str(d.get("CarClassShortName") or ""),
                                                   str(d.get("CarScreenName") or ""), d.get("CarClassID")),
                place=place[idx], laps=c.laps, lap_frac=c.frac, x=x, y=y, speed_kph=c.speed * 3.6,
                in_pit=in_pit, last_lap_s=last,
                last_sectors=sectors, cur_sectors=cur, pit_stops=c.pit_stops, lap_start_s=lap_start,
                compound=compound, compound_from=compound_from, out=outs.get(idx), pit_detail=detail,
                # Off the track (CarIdxTrackSurface OffTrack), for the stopped or slow car call
                # (hazards.py); iRacing gives no side. None: not in the world. NOT YET SEEN LIVE.
                off_track=surface[idx] == SURF_OFF_TRACK if surface[idx] != SURF_NOT_IN_WORLD else None,
                # A lap with the car off the track, or the player's with a 1x on it, does not count for
                # pace (see the notes at the top).
                lap_counts=False if c.off_lap or c.inc_lap else None,
                last_lap_counts=False if c.last_off is False or c.last_inc is False else None,
                best_lap_s=self._own_best(c, last, best) if idx == player_id else (
                    best if best > 0 and math.isfinite(best) else None),
                # Its share of the lap's time from CarIdxEstTime (the time gaps: see the notes at the top).
                est_frac=None if est_raw is None else est_fraction(
                    est_raw[idx], _num(d.get("CarClassEstLapTime")), c.frac,
                    surface[idx] != SURF_NOT_IN_WORLD and pct_raw[idx] >= 0.0)))

        player = self._cars[player_id]
        self._map(v, player, mine[3], t)
        self.outline_rev = outline.rev + self._ends_rev

        fcy = bool(flags & (FLAG_CAUTION | FLAG_CAUTION_WAVING)) and not finished
        local = bool(flags & (FLAG_YELLOW | FLAG_YELLOW_WAVING))
        yellow = [True, True, True] if fcy else [False, False, False]
        if local and not fcy and not finished:
            # A local yellow is shown to the driver near the incident: light the sector the car is in.
            b1, b2 = ends or (1 / 3, 2 / 3)
            yellow[0 if player.frac < b1 else 1 if player.frac < b2 else 2] = True
        flag = "finish" if finished else "yellow" if fcy else "green"
        settling = is_race and (self._green_at is None or t - self._green_at < GREEN_SETTLE_S)

        clock = self._clock_left(v, session, t, state)
        white = bool(flags & FLAG_WHITE)
        if is_race and state >= STATE_RACING:
            clock = self._race_clock(clock, t, white)
            if white and self._white_end is None and not finished and self._order:
                # The white flag: the leader is on the race's last lap (iRacing's white-flag rule: a
                # timed race ends at the leader's first crossing after the white flag, not after the
                # clock). Its laps at the flag are then a fact, as a lap limit is (racelength). A
                # leader over the line with its lap count not up yet (waiting at the line), or still
                # in the last tenth of the lap (the flag a moment ahead of the lap distance: the flag
                # is shown at the line), is on the lap after: a lap too many here is put right by the
                # chequered flag, a lap too few would end the race a lap early. NOT YET SEEN LIVE.
                lead = self._cars.get(self._order[0])
                if lead is not None:
                    at_line = lead.wrap_at is not None or lead.frac >= WHITE_AT_LINE_FRAC
                    self._white_end = lead.laps + 1 + (1 if at_line else 0)
        max_laps = self._max_laps(v, session) if is_race else None
        time_left = self._time_left(clock, max_laps, cars, dinfo, me)
        fuel = v.get("FuelLevel")
        if fuel is not None and math.isfinite(fuel) and not hold:
            # (Not while the player is away: iRacing sends a team member who is not driving no fuel figure.)
            self._fuel_last = max(0.0, float(fuel))
        fuel = self._fuel_last                   # a broken reading: the last good one, not an empty tank
        self._fuel_seen = max(self._fuel_seen, fuel)
        tyre_extra = {"game": "iracing"}
        # The tyres as measured in the pit stall, the tyres changed there and a garage visit (StallTyres).
        in_stall = bool(v.get("PlayerCarInPitStall")) if v.has("PlayerCarInPitStall") \
            else surface[player_id] == SURF_PIT_STALL
        if hold:
            raw_tread = self._stall.raw          # away: the tyres as last read, nothing measured or changed
        else:
            raw_tread = self._tread(v)
            self._stall.update(t, raw_tread, tyre_temps(v), in_stall, bool(v.get("IsInGarage")),
                               _int(v.get("PitSvFlags")) if v.has("PitSvFlags") else None,
                               _num(v.get("PitRepairLeft")), servicible=bool(flags & FLAG_SERVICIBLE), lap=player.laps)
        repair = repair_values(v)
        if hold:
            repair = dict(self._repair_held or {"tread_live": False})
        else:
            self._repair_held = repair
        # The fuel set in the pit menu (PitSvFuel with PitSvFlags' FuelFill: menufuel.py), held at its last
        # reading with the player driving while away.
        if hold:
            menu_fuel = self._menu_fuel_held
        else:
            menu_fuel = self._menu_fuel_held = pit_menu_fuel(v)
        why = {"lap": [w for w, on in (("off_track", player.off_lap), ("incident_1x", player.inc_lap)) if on],
               "last": [w for w, on in (("off_track", player.last_off is False),
                                        ("incident_1x", player.last_inc is False)) if on]}
        if tyre_names:
            tyre_extra["compounds_available"] = list(dict.fromkeys(tyre_names.values()))
        if v.has("PitSvTireCompound"):           # the compound set for the next pit stop ...
            tyre_extra["pit_menu_tyres"] = tyre_names.get(_int(v.get("PitSvTireCompound"), -1))
            # ... only when a tyre change is ticked (PitSvFlags, the four tyre bits): else no change,
            # as Le Mans Ultimate's "No Change", and the app knows the menu is not set to new tyres.
            if v.has("PitSvFlags") and not _int(v.get("PitSvFlags"), 0) & PIT_SV_TYRE_BITS:
                tyre_extra["pit_menu_tyres"] = None
        return Snapshot(
            elapsed_s=t, time_left_s=time_left, flag=flag, yellow_sectors=yellow, cars=cars,
            player_id=player_id, fuel_l=fuel, fuel_capacity_l=self._capacity(dinfo), energy_pct=None,
            track_name=track, track_length_m=length, finished=finished,
            tyre_tread_pct=self._stall.tread(raw_tread), tyre_compound=self._compound(v, dinfo),
            extra={"no_racing": settling, "sector_ends": ends, "full_course_yellow": fcy,
                   # For the race-length forecast: a lap limit if the race has one, the clock on its
                   # own (time_left_s folds the two together), and whether the player is over the line.
                   "max_laps": max_laps, "clock_left_s": clock if clock and clock > 0 else None,
                   # Outside a race: once the lap after the clock is finished at the line (ClockLap), or
                   # the cool-down. While that lap is driven extra["clock_lap"] is True; from the update
                   # that crossed the line on, extra["clock_lap_done"] is (as Le Mans Ultimate's).
                   "player_finished": (player_id in self._finished or state >= STATE_COOLDOWN) if is_race
                   else clock_lap == "done" or (finished and state >= STATE_COOLDOWN),
                   "clock_lap": clock_lap == "lap", "clock_lap_done": clock_lap == "done",
                   # A race: the white flag (SessionFlags' White bit, the last lap) and the leader's laps
                   # at the flag once it has been shown ("race_end_laps", None before): for the race's
                   # length (racelength, iRacing's white-flag rule). The grid holding the places
                   # ("grid_order": until the leader starts lap 1). NOT YET SEEN LIVE.
                   "white_flag": white if is_race else False, "race_end_laps": self._white_end if is_race else None,
                   "grid_order": on_grid,
                   # Whether the player has crossed the line under the flag (the chequered flag on the
                   # screens, engineer._note_chequered): at the cool-down every car is "finished", one
                   # parked or in the garage too. None before the flag and outside a race.
                   "player_took_flag": player_id in self._finished if finished and is_race else None,
                   "session": 10 if is_race else 9 if "warm" in kind else 5 if "qual" in kind
                   else 1 if "practice" in kind else 0,
                   # Lone Qualify (SessionType "Lone Qualify"): the car alone on the track, so no stopped
                   # or slow car ahead is called (hazards.py). NOT YET SEEN LIVE.
                   "lone_qualify": "lone" in kind,
                   # The player not driving the car now (model.not_driven, NOT_IN_CAR): "replay" (a replay
                   # playing, at live time too), "team-mate" (a team race: the car on the track with
                   # IsOnTrack false), "not in car" (the same outside a team race); None while the
                   # player drives. Away, "in_realtime" is False as at Le Mans Ultimate's monitor: no
                   # lap, fuel, tyre, practice or car book figure is taken and no driving call is made;
                   # the standings go on. NOT YET SEEN LIVE.
                   "not_driving": away, **({"in_realtime": False} if away else {}),
                   "new_tyres_left": self._new_tyres(v), "session_state": state, "session_flags": flags,
                   # The pits open or closed (PitsOpen; None when not published): under a caution with
                   # them closed (model.pits_closed) no stop is cheap, no undercut or cover is offered
                   # (engineer._undercut) and no box call is made (pitcalls). NOT YET SEEN LIVE.
                   "pits_open": bool(v.get("PitsOpen")) if v.has("PitsOpen") else None,
                   # A penalty to serve: the black flag in the player's CarIdxSessionFlags (the
                   # telemetry does not say drive-through or stop-and-go), not when furled: a furled
                   # black flag is the slow-down warning ("slow_down"). None when it is not published.
                   **black_flag(v, player_id, flags, qualifying=not is_race and "qual" in kind),
                   # Tyre temperatures: none live. iRacing measures them (and the tread) only in the pit
                   # stall, so on track they are an old reading: the last reading, its age and the
                   # tyres changed since ("tyre_stall", StallTyres.stall; radio.py says it once after
                   # the stop and the screens show it), never a live figure for a cold or hot call, the
                   # lap's peak or the lap log; the fittings so far ("tyre_change": the tyre tracker
                   # counts the set at once); an oval (WeekendInfo TrackType: no cold tyre call there).
                   **_tyre_temp_fields(None), "tyre_optimal_c": None,
                   "tyre_stall": self._stall.stall(t, in_stall), "tyre_change": dict(self._stall.change),
                   "oval": is_oval(weekend),
                   # For the traffic calls (traffic.py): the blue flag, and each class's speed as
                   # iRacing gives it (CarClassRelSpeed, CarClassEstLapTime), by the class names used here.
                   "blue_flag": bool(flags & FLAG_BLUE), **class_speeds(drivers, classes),
                   # Team races: the car is named by its team, so who is driving it now is given
                   # apart (the team's drivers are not in the telemetry: --drivers names them).
                   "team_racing": team, "driver_name": str(mine[1].get("UserName") or "").strip() or None,
                   # The player's car MODEL as iRacing names it on screen (never a team's or a driver's
                   # name) and its tank, for the car book (datarun.py).
                   "car": str(me.get("CarScreenName") or "").strip() or None,
                   "capacity_l": self._capacity(dinfo),
                   # Incidents and damage (hits.py): the incident points, the repair left to do in the pits,
                   # and that the tread is not measured on track (see the notes at the top).
                   **repair,
                   # The pit limiter (limiter.py): EngineWarnings' pit speed limiter bit, not on ovals, and
                   # not live while the player is not driving (a replay, a team-mate's stint).
                   **limiter_values(v, weekend, driving=away is None),
                   # The fuel set in the pit menu (pit_menu_fuel: the litres to add, 0 with fuel not
                   # ticked), checked against the next stop as Le Mans Ultimate's FUEL item (menufuel.py).
                   "pit_menu_fuel": menu_fuel,
                   # What marked the player's lap not counted (CarSnap.lap_counts / last_lap_counts False):
                   # "off_track" (PlayerTrackSurface), "incident_1x" (a 1x), for the lap log's invalid_from.
                   "lap_invalid_why": why, **tyre_extra},
            weather=self._weather(v))

    def _away(self, v: Telemetry, t: float, in_world: bool, team: bool) -> tuple[str | None, bool]:
        """(Why the player is not driving the car now (extra "not_driving"), or None; whether the player's
        own telemetry is to be held, not read: IsOnTrack false with the car in the world even for a
        moment, or a replay with the car in the world). The car in the world
        with IsOnTrack false for OFF_CAR_S (not a moment's mismatch as the driver gets in): in a team
        race a team-mate drives it, "team-mate". Else a replay playing (IsReplayPlaying, at any clock:
        watching the race live, or the app started during a replay; CrewChief V4 stops its fuel sums on
        it alone): "replay". Else the car in the world without the player in it: "not in car". A replay
        that went back in time never gets here (REPLAY)."""
        if v.has("IsOnTrack") and not v.get("IsOnTrack") and in_world:
            if self._off_since is None:
                self._off_since = t
        else:
            self._off_since = None
        off = self._off_since is not None and t - self._off_since >= OFF_CAR_S
        replay = bool(v.get("IsReplayPlaying"))
        why = "team-mate" if off and team else "replay" if replay else "not in car" if off else None
        # Held: IsOnTrack false with the car in the world, from the first moment, and a replay with the car
        # in the world. With the car out of it (the garage) the figures are read as before: the garage's
        # tyre reset and the fuel set there still count.
        return why, self._off_since is not None or (replay and in_world)

    @staticmethod
    def _tyre_names(dinfo: dict) -> dict[int, str]:
        """The player's car's tyre list from the session text: {TireIndex: TireCompoundType}."""
        out = {}
        for tyre in _list(dinfo.get("DriverTires")):
            if isinstance(tyre, dict):
                idx, name = _int(tyre.get("TireIndex")), str(tyre.get("TireCompoundType") or "").strip()
                if idx is not None and name:
                    out[idx] = name
        return out

    def _weather(self, v: Telemetry) -> Weather | None:
        """The weather variables, each looked up by name (None: this build does not publish it).
        NOT YET SEEN LIVE: TrackWetness in rain, and Precipitation's scale: 0..1 is taken, until a
        value above 1 is seen, and from then on the session is read as 0..100 (weather.norm_precip).
        None when the sim publishes none of them."""
        names = ("TrackWetness", "Precipitation", "WeatherDeclaredWet", "Skies", "TrackTempCrew", "TrackTemp",
                 "AirTemp", "WindVel")
        if not any(v.has(n) for n in names):
            return None
        raw = finite(v.get("Precipitation"))
        if raw is not None and raw > 1.0:
            self._precip_pct = True
        enum = _int(v.get("TrackWetness"), 0)
        skies = finite(v.get("Skies"))
        declared = v.get("WeatherDeclaredWet")
        track = finite(v.get("TrackTempCrew"))
        if track is None:
            track = finite(v.get("TrackTemp"))
        wind = finite(v.get("WindVel"))
        return Weather(rain=norm_precip(raw, percent=self._precip_pct), wetness=IRACING_WETNESS.get(enum),
                       words=IRACING_WET_WORDS.get(enum) if enum in IRACING_WETNESS else None,
                       track_temp_c=track, air_temp_c=finite(v.get("AirTemp")),
                       wind_ms=None if wind is None else max(0.0, wind),
                       clouds=None if skies is None else unit(skies / 3.0),
                       declared_wet=None if declared is None else bool(declared), source="iracing")

    def _follow(self, c: _Car, t: float, laps_raw: int, pct: float, in_world: bool, on_pit_road: bool,
                last_raw: float, ends: list[float] | None, length: float, speed_ms: float | None) -> None:
        """Bring one car's record up to date: laps, lap fraction, crossings, speed, stops."""
        if not in_world:
            # In the garage, or gone: keep its last laps and place, standing still in the pits.
            c.speed, c.prev, c.timed, c.on_pit_road, c.early = 0.0, None, False, True, False
            c.samples.clear()
            c.splits = [None, None]
            return
        known, c.seen = c.seen, True
        laps = max(0, laps_raw)
        frac = min(0.9999, max(0.0, pct))
        if not known:
            c.laps = laps                        # first sighting: no crossing seen yet
        went_up = laps > c.laps
        if on_pit_road and not c.on_pit_road:
            c.pit_stops += 1                     # into the pit lane: a stop (a drive-through counts too)
        c.on_pit_road = on_pit_road
        if laps < c.laps:                        # the count went back (a reset): time nothing across it
            c.timed, c.prev, c.lap_start = False, None, None
            c.samples.clear()
        if (known and c.prev and laps == c.laps and c.prev[1] > 0.9 and frac < 0.1
                and (c.wrap_at is None or t - c.wrap_at < LAP_TIME_WAIT_S)):
            # Over the line, but the lap count has not gone up yet: wait at the line for it
            # (a few seconds at most), so the car does not drop a lap for a moment.
            if c.wrap_at is None:
                c.wrap_at = t
            c.frac = 0.9999
            if plausible_speed(speed_ms):
                c.speed = max(0.0, speed_ms)
            return
        c.wrap_at = None
        if frac > 0.9 and (went_up or (c.early and laps == c.laps)):
            # The count went up a moment before the position wrapped: the car is at the start of
            # the new lap until the position wraps too (so no split point is passed meanwhile).
            frac, c.early = 0.0, True
        else:
            c.early = False
        # On the grid the car sits just before the line with no laps done: that is the start
        # of lap 1, not 98% of the way round it.
        if not c.started:
            if laps > 0 or frac < 0.5:
                c.started = True
            else:
                frac = 0.0
        prev = c.prev
        if went_up:
            cross = t
            if prev and prev[1] > 0.5 and t > prev[0]:
                span = 1.0 - prev[1] + frac
                if span > 0:
                    cross = prev[0] + (1.0 - prev[1]) / span * (t - prev[0])
            c.own_last = cross - c.lap_start if c.timed and c.lap_start is not None else None
            c.last_split = None
            if ends and c.timed and c.lap_start is not None and None not in c.splits:
                c.last_split = (c.splits[0] - c.lap_start, c.splits[1] - c.splits[0])
            c.pending = (last_raw, t + LAP_TIME_WAIT_S)
            # Back from the garage with more laps: the crossing was not seen, so its time is not known.
            c.lap_start, c.timed = (cross, True) if prev is not None else (None, False)
            c.splits = [None, None]
            if ends and c.timed and frac > 0 and t > cross:
                # A gap in the samples that spans the line and a split point: timed from the line.
                for k, b in enumerate(ends):
                    if b <= frac:
                        c.splits[k] = cross + b / frac * (t - cross)
        elif prev and frac < prev[1] - 0.1:
            c.timed = False                      # moved back round the lap (a tow, a reset)
        if ends and prev and not went_up and c.timed:
            for k, b in enumerate(ends):
                if c.splits[k] is None and prev[1] < b <= frac and t > prev[0]:
                    c.splits[k] = prev[0] + (b - prev[1]) / (frac - prev[1]) * (t - prev[0])
        # Speed: the player's from the car; the others' from how fast their distance grows.
        dist = laps + frac
        if c.samples and dist < c.samples[-1][1] - 0.5:
            c.samples.clear()
        if not c.samples or t > c.samples[-1][0]:
            c.samples.append((t, dist))
        while len(c.samples) > 2 and t - c.samples[1][0] >= SPEED_SPAN_S:
            c.samples.popleft()
        if speed_ms is not None:
            # The player's own Speed: a wild figure (not plausible_speed) keeps the last good one.
            if plausible_speed(speed_ms):
                c.speed = max(0.0, speed_ms)
        elif len(c.samples) >= 2 and t - c.samples[0][0] >= 0.2:
            # Another car (or the player away): from its lap distance. A jump in it (the network
            # correcting a car's position) gives a speed no car does: the last good one is kept.
            t0, d0 = c.samples[0]
            worked = (dist - d0) * length / (t - t0)
            if plausible_speed(worked):
                c.speed = max(0.0, worked)
        elif not c.started:
            c.speed = 0.0
        c.laps, c.frac, c.prev = laps, frac, (t, frac)

    @staticmethod
    def _watch_off(c: _Car, laps_before: int, surf, aside: bool, need: int) -> None:
        """Whether the car leaves the track on the lap in progress (`surf` its irsdk_TrkLoc now, seen
        OffTrack in `need` updates in a row), and at the line the verdict on the lap just done: False
        when it was off (it does not count for pace), else None (not known: iRacing gives no flag).
        `aside`: in the pit lane or out of the world now, not judged (and a run of offs starts again)."""
        if c.laps != laps_before:
            # Over the line (or a lap count that jumped or went back: nothing seen of those laps).
            c.last_off = False if c.off_lap and c.laps == laps_before + 1 else None
            c.off_lap, c.off_run = False, 0
        if aside or _int(surf, SURF_ON_TRACK) != SURF_OFF_TRACK:
            c.off_run = 0
            return
        c.off_run += 1
        if c.off_run >= need:
            c.off_lap = True

    def _watch_incident(self, c: _Car, laps_before: int, t: float, aside: bool, own: bool, *,
                        judged: bool, points: int | None) -> None:
        """The player's 1x: PlayerCarMyIncidentCount up by exactly 1 since the last reading (iRacing's
        four wheels off; 2x and 4x are a spin or contact, not a cut) marks the lap in progress as not
        counted (c.inc_lap), and at the line the verdict on the lap just done (c.last_inc: False when
        marked, else None), as CrewChief V4's iRacing mapper marks the lap invalid. Not on the out-lap
        or a lap with time in the pit lane or out of the world (`aside`: c.pit_lap), not before a race's
        green flag (`judged` False: the grid, the pace laps), and not while the player is not driving
        (`own` False: the count is not read then, and the first reading back starts afresh). A 1x within
        INCIDENT_LAG_S of the line, with the car seen off the track on the lap before (that lap already
        marked) and not on this one, is that off's, a moment late: the new lap is not marked. A count
        that goes down (a new session) starts afresh. NOT YET SEEN LIVE."""
        if c.laps != laps_before:
            c.last_inc = False if c.inc_lap and c.laps == laps_before + 1 else None
            c.inc_lap = False
            c.pit_lap = aside
            c.line_at = t
        if aside:
            c.pit_lap = True
        if not own or points is None or points < 0:
            self._inc_seen = None if not own else self._inc_seen
            return
        before, self._inc_seen = self._inc_seen, points
        if before is None or points - before != 1 or not judged or c.pit_lap:
            return
        if c.line_at is not None and 0.0 <= t - c.line_at < INCIDENT_LAG_S and c.last_off is False \
                and not c.off_lap and c.off_run == 0:
            return                               # the lap before's off, counted a moment late
        c.inc_lap = True

    @staticmethod
    def _own_best(c: _Car, last: float | None, best: float) -> float | None:
        """The player's best lap: iRacing's CarIdxBestLapTime, unless it is a lap this reader marked not
        counted (off the track or a 1x: c.last_off / c.last_inc False). Then the quicker of the game's
        best before that lap and the laps seen not marked, as lapcount.py has it for Le Mans Ultimate
        (None when there is neither). iRacing leaves out of the best the laps it takes away itself
        (qualifying); with a best that is no marked lap nothing changes. Only the game's own lap time
        counts for the laps seen (not the reader's own, sent while the game's has not come yet)."""
        if last is not None and last > 0:
            if c.last_off is False or c.last_inc is False:
                if not any(abs(last - d) <= BEST_TOLERANCE_S for d in c.dropped):
                    c.dropped = (c.dropped + [float(last)])[-20:]
            elif c.pending is None and (c.own_best is None or last < c.own_best):
                c.own_best = float(last)
        if not (best > 0 and math.isfinite(best)):
            return None
        if not any(abs(best - d) <= BEST_TOLERANCE_S for d in c.dropped):
            c.good_best = best
            return best
        got = [x for x in (c.good_best, c.own_best) if x is not None and x > 0]
        return min(got) if got else None

    @staticmethod
    def _last_lap(c: _Car, raw: float, t: float) -> float | None:
        """The last lap time: the game's, unless the lap count has just gone up and the game's
        figure has not caught up yet (then the reader's own time from the crossing)."""
        if c.pending is not None:
            before, until = c.pending
            if raw == before and t < until:
                return c.own_last
            c.pending = None
        return raw if raw > 0 and math.isfinite(raw) else None

    def _note_finishers(self, entries: list) -> None:
        """After the chequered flag, a car is finished when it next crosses the line (the leader
        as the flag comes out). They are then placed in the order they finished."""
        if self._flag_laps is None:
            self._flag_laps = {idx: c.laps for idx, _d, c, *_ in entries}
            lead = self._order[0] if self._order else None
            if lead in self._cars and self._cars[lead].frac < 0.5:
                self._finished.append(lead)      # its crossing is the one that brought the flag out
        for idx, _d, c, *_ in entries:
            if idx not in self._finished and c.laps > self._flag_laps.get(idx, c.laps):
                self._finished.append(idx)

    def _places(self, entries: list, racing: bool, grid: dict[int, int] | None = None,
                on_grid: bool = False) -> dict[int, int]:
        """Unique places 1..N. A race on the grid (`on_grid`: until the leader starts lap 1) with the
        qualifying results: the grid (`grid`, grid_order), cars with no row after it. A race once
        running: distance covered (finished cars in the order they finished), level cars by iRacing's
        position, then the grid. Before the green with no grid, and in practice or qualifying:
        iRacing's own position."""
        grid = grid or {}

        def key(e):
            idx, _d, c, _pit, pos, *_ = e
            pos = pos if pos > 0 else 9999
            if on_grid:
                return (grid.get(idx, 10 ** 4), pos, idx)
            if not racing:
                return (pos, idx)
            if idx in self._finished:
                return (-(c.laps + 0.99999), self._finished.index(idx), idx)
            return (-(c.laps + c.frac), 10 ** 6 + pos, grid.get(idx, 10 ** 4), idx)
        self._order = [e[0] for e in sorted(entries, key=key)]
        return {idx: i + 1 for i, idx in enumerate(self._order)}

    def _map(self, v: Telemetry, player: _Car, in_pit: bool, t: float) -> None:
        """Feed the player's car to the map recorder; make the map from the first clean lap that was
        well clear of the pits at both ends (MAP_PIT_MARGIN_S)."""
        outline, rec = self._outline, self._recorder
        if (outline.complete and not outline.redrawing) or rec is None:
            return
        if in_pit:
            self._map_pit_t, self._map_held = t, None   # the lap just finished ran into the pits
        speed = v.get("Speed")
        if speed is not None and not plausible_speed(speed):
            # A wild Speed (plausible_speed): the car's last good speed for the slow check, so a spike
            # neither counts as a lap worth mapping nor throws away the lap being drawn. NOT YET SEEN LIVE.
            speed = player.speed
        on_track = v.get("IsOnTrack")
        clean = (not in_pit and player.prev is not None and (speed or 0.0) > MAP_MIN_SPEED
                 and v.get("PlayerTrackSurface", SURF_ON_TRACK) == SURF_ON_TRACK
                 and (on_track is None or bool(on_track)))
        lat, lon = v.get("Lat"), v.get("Lon")
        latlon = (lat, lon) if lat and lon and math.isfinite(lat) and math.isfinite(lon) else None
        heading = v.get("YawNorth")
        heading = heading if heading is not None and math.isfinite(heading) else None
        lap = rec.feed(player.frac, v.get("LapDist"), heading, latlon, clean, t)
        pit_t = self._map_pit_t
        if lap and (pit_t is None or (rec.done_began is not None and rec.done_began - pit_t >= MAP_PIT_MARGIN_S)):
            self._map_held = (t + MAP_PIT_MARGIN_S, lap)
        held = self._map_held
        if held and t >= held[0]:
            self._map_held = None
            outline.from_lap(held[1])

    def _race_clock(self, clock: float | None, t: float, white: bool) -> float | None:
        """A race's clock once it is running. iRacing may set the clock going again at the white flag
        (to let slower classes finish) or once it reaches 0 (CrewChief V4's RaceTime notes it): from the
        white flag, or from the clock run out after it was seen running, the clock is held to when it
        was to run out then, so a clock set going again never adds laps to the race. Before either: as
        read. A clock set going again on the very update the white flag comes out is held to when it
        was to run out as last read before. NOT YET SEEN LIVE."""
        if clock is None:
            return None
        if self._clock_end is None and (white or (clock <= 0 and self._clock_ran)):
            end = t + clock
            self._clock_end = end if self._clock_proj is None else min(end, self._clock_proj)
        elif self._clock_end is None and clock > 0:
            self._clock_ran = True
            self._clock_proj = t + clock         # when it is to run out, as of this update
        if self._clock_end is None:
            return clock
        return max(0.0, min(clock, self._clock_end - t))

    @staticmethod
    def _clock_left(v: Telemetry, session: dict, t: float, state: int = STATE_RACING) -> float | None:
        """Seconds left on the session clock; None when there is no time limit."""
        left = v.get("SessionTimeRemain")
        if left is not None and left < 0 and state < STATE_RACING:
            # iRacing sends -1 until the session is running: the whole length is still to come.
            left = _num(session.get("SessionTime"))
        elif left is None:                       # an older build: from the session text
            total = _num(session.get("SessionTime"))
            left = None if total is None else total - t
        if left is None or not math.isfinite(left) or left >= UNLIMITED_TIME - 1000.0:
            return None
        return max(0.0, float(left))             # it goes below zero once the clock has run out

    @staticmethod
    def _max_laps(v: Telemetry, session: dict) -> int | None:
        total = v.get("SessionLapsTotal")
        if total is None:
            total = _int(session.get("SessionLaps"))
        return int(total) if total is not None and 0 < total < 32000 else None

    @staticmethod
    def _time_left(clock: float | None, max_laps: int | None, cars: list[CarSnap], dinfo: dict,
                   me: dict) -> float:
        """The clock, or with a lap limit the leader's laps left at the leader's pace (as LmuSource)."""
        left = clock if clock is not None else 0.0
        if max_laps:
            leader = min(cars, key=lambda c: c.place)
            ref = leader.best_lap_s or leader.last_lap_s or _num(me.get("CarClassEstLapTime")) \
                or _num(dinfo.get("DriverCarEstLapTime"))
            if ref and ref > 0:
                by_laps = max(0.0, max_laps - (leader.laps + leader.lap_frac)) * ref
                left = by_laps if left <= 0 else min(left, by_laps)
        return max(0.0, left)

    def _capacity(self, dinfo: dict) -> float:
        """Usable tank: the car's tank times the share of it the series allows."""
        tank = _num(dinfo.get("DriverCarFuelMaxLtr")) or 0.0
        share = _num(dinfo.get("DriverCarMaxFuelPct"))
        if share is None or share <= 0:
            share = 1.0
        elif share > 1.5:                        # given as a percentage after all
            share /= 100.0
        cap = tank * min(1.0, share)
        return cap if cap > 0 else max(self._fuel_seen, 1.0)

    @staticmethod
    def _tread(v: Telemetry) -> list[float] | None:
        """Tread left per wheel, 100 = new: the most worn of the three strips across each tyre.

        iRacing's wear values are 0..1 (1 = new; guarded in case a build sends 0..100). They
        are measured only in the pit stall, so between stops this is the last measurement.
        """
        out = []
        for w in WHEELS:
            strips = [v.get(f"{w}wear{s}") for s in "LMR"]
            strips = [x for x in strips if x is not None and math.isfinite(x)]
            if not strips:
                return None
            out.append(min(strips))
        if not any(x > 0 for x in out):
            return None                          # nothing measured yet
        scale = 1.0 if max(out) > 1.5 else 100.0
        return [min(100.0, max(0.0, x * scale)) for x in out]

    @staticmethod
    def _compound(v: Telemetry, dinfo: dict) -> str | None:
        idx = v.get("PlayerTireCompound")
        if idx is None:
            return None
        for tyre in _list(dinfo.get("DriverTires")):
            if isinstance(tyre, dict) and _int(tyre.get("TireIndex")) == idx:
                name = str(tyre.get("TireCompoundType") or "").strip()
                return name or None
        return None

    @staticmethod
    def _new_tyres(v: Telemetry) -> int | None:
        """Unused single tyres left, when the series limits them (255 = unlimited)."""
        corners = [v.get(f"{w}TiresAvailable") for w in WHEELS]
        if all(x is not None for x in corners):
            if all(0 <= x < 255 for x in corners):
                return 4 * min(corners)
            return None
        sets = v.get("TireSetsAvailable")
        return 4 * sets if sets is not None and 0 <= sets < 255 else None


# -- diagnostics ----------------------------------------------------------------------

USED_VARS = REQUIRED_VARS + (
    "SessionTimeRemain", "SessionLapsTotal", "SessionLapsRemainEx", "SessionUniqueID", "IsReplayPlaying",
    "IsOnTrack", "OnPitRoad", "PlayerTrackSurface", "Speed", "YawNorth", "LapDist", "LapDistPct", "Lat", "Lon",
    "LapLastLapTime", "PlayerTireCompound", "CarIdxOnPitRoad", "CarIdxPosition", "CarIdxLastLapTime",
    "CarIdxBestLapTime", "CarIdxLap", "TireSetsAvailable", *[f"{w}TiresAvailable" for w in WHEELS],
    *[f"{w}wear{s}" for w in WHEELS for s in "LMR"])
# The weather and every car's tyre compound: each optional, listed on a line of their own.
WEATHER_VARS = ("TrackWetness", "Precipitation", "WeatherDeclaredWet", "Skies", "TrackTempCrew", "TrackTemp",
                "AirTemp", "WindVel", "CarIdxTireCompound", "PitSvTireCompound", "PitSvFlags")
# The tyre temperatures and the pit stall (StallTyres): optional too, with a line of their own.
TYRE_TEMP_VARS = (*[f"{w}tempC{s}" for w in WHEELS for s in "LMR"], "PlayerCarInPitStall", "IsInGarage")
# Incident points and the repair left (hits.py): optional, with a line of their own.
REPAIR_VARS = ("PlayerCarMyIncidentCount", "PitRepairLeft", "PitOptRepairLeft")
# The pit limiter (limiter.py): optional, with a line of its own.
LIMITER_VARS = ("EngineWarnings",)
# The fuel set in the pit menu (pit_menu_fuel, menufuel.py): optional, with a line of its own.
MENU_FUEL_VARS = ("PitSvFuel", "PitSvFlags")


def _report(map_name: str = MAP_NAME, polls: int | None = None) -> None:
    """Print what the reader sees, once a second, to check against the sim's own screens.
    `polls`: stop after this many reads (for the tests); None = until Ctrl+C."""
    src = IracingSource(cache_dir=None, map_name=map_name)
    said, listed = None, False
    while polls is None or polls > 0:
        if polls is not None:
            polls -= 1
        try:
            frame = src.memory.read()
            snap = src._snapshot(frame)
        except (SourceNotReady, _Busy) as exc:
            if str(exc) != said:
                said = str(exc)
                print(said or "The sim was writing every row: trying again.")
            if polls != 0:
                time.sleep(1.0)
            continue
        said = None
        v, info = frame.values, frame.info
        if not listed:
            listed = True
            print(f"mapping {frame.size} bytes, tick rate {frame.tick_rate}, {len(v.vars)} variables")
            print(f"  used and missing: {[n for n in USED_VARS if not v.has(n)]}")
            print(f"  Lat/Lon live: {v.has('Lat') and v.has('Lon')}")
            print(f"  weather and compound vars missing: {[n for n in WEATHER_VARS if not v.has(n)]}")
            print(f"  tyre temperature vars missing: {[n for n in TYRE_TEMP_VARS if not v.has(n)]}")
            print(f"  incident and repair vars missing: {[n for n in REPAIR_VARS if not v.has(n)]}")
            print(f"  pit limiter vars missing: {[n for n in LIMITER_VARS if not v.has(n)]}")
            print(f"  pit menu fuel vars missing: {[n for n in MENU_FUEL_VARS if not v.has(n)]}")
        weekend = _dict(info.get("WeekendInfo"))
        me = next(c for c in snap.cars if c.id == snap.player_id)
        classes = sorted({str(d.get("CarClassShortName") or "") + "|" + str(d.get("CarClassID") or "")
                          for d in _list(_dict(info.get("DriverInfo")).get("Drivers")) if isinstance(d, dict)})
        print(f"\ntick {frame.tick} | session text #{frame.info_update} | {snap.track_name} "
              f"{snap.track_length_m:.0f} m (TrackLength {weekend.get('TrackLength')!r}) | sim mode "
              f"{weekend.get('SimMode')!r} | {len(snap.cars)} cars | raw classes (short|id) {classes}")
        print(f"  time: SessionTime {v.get('SessionTime'):.1f}  SessionTimeRemain {v.get('SessionTimeRemain')}  "
              f"laps total {v.get('SessionLapsTotal')} left {v.get('SessionLapsRemainEx')}  -> left "
              f"{snap.time_left_s:.1f} s  max laps {snap.extra['max_laps']}  clock {snap.extra['clock_left_s']}")
        print(f"  session {v.get('SessionNum')} unique {v.get('SessionUniqueID')} state {v.get('SessionState')} "
              f"flags 0x{(v.get('SessionFlags') or 0) & 0xFFFFFFFF:08x} replay {v.get('IsReplayPlaying')} -> "
              f"{snap.flag} {snap.yellow_sectors} no_racing {snap.extra['no_racing']} "
              f"session {snap.extra['session']} sector ends {snap.extra['sector_ends']}")
        grid_rows = _list(_dict(info.get("QualifyResultsInfo")).get("Results"))
        print(f"  end and grid: white flag {snap.extra.get('white_flag')}  race end laps "
              f"{snap.extra.get('race_end_laps')}  clock lap {snap.extra.get('clock_lap')} done "
              f"{snap.extra.get('clock_lap_done')}  QualifyResultsInfo rows {len(grid_rows)}  grid order "
              f"{snap.extra.get('grid_order')}  CarIdxLap {None if not v.has('CarIdxLap') else list(v.get('CarIdxLap')[:8])}")
        pid = snap.player_id
        print(f"  you raw: lap completed {v.array('CarIdxLapCompleted', pid + 1, None)[pid]}  pct "
              f"{v.get('LapDistPct')}  LapDist {v.get('LapDist')}  Speed {v.get('Speed')}  YawNorth "
              f"{v.get('YawNorth')}  last {v.get('LapLastLapTime')}  pit road {v.get('OnPitRoad')}  surface "
              f"{v.get('PlayerTrackSurface')}  on track {v.get('IsOnTrack')}")
        print(f"  pit limiter: EngineWarnings {v.get('EngineWarnings')}  track type {weekend.get('TrackType')!r} -> "
              f"{snap.extra.get('limiter')}")
        fuel_var = v.vars.get("PitSvFuel")
        print(f"  pit menu fuel: PitSvFuel {v.get('PitSvFuel')} (unit {fuel_var.unit if fuel_var else None!r})  "
              f"PitSvFlags {v.get('PitSvFlags')}  -> {snap.extra.get('pit_menu_fuel')}")
        print(f"  lap counts: incidents {v.get('PlayerCarMyIncidentCount')}  surface {v.get('PlayerTrackSurface')}  "
              f"-> this lap {me.lap_counts} last {me.last_lap_counts} {snap.extra.get('lap_invalid_why')}")
        print(f"  you app: #{me.number} {me.driver} [{me.cls}] P{me.place} lap {me.laps + 1} "
              f"{me.lap_frac * 100:.1f}% {me.speed_kph * 0.621371:.0f} mph pit={me.in_pit} last {me.last_lap_s} "
              f"best {me.best_lap_s} sectors {me.last_sectors} this lap {me.cur_sectors} stops {me.pit_stops}")
        wear = {w: [v.get(f"{w}wear{s}") for s in "LMR"] for w in WHEELS}
        print(f"  raw fuel {v.get('FuelLevel')} L  tank {_dict(info.get('DriverInfo')).get('DriverCarFuelMaxLtr')} x "
              f"{_dict(info.get('DriverInfo')).get('DriverCarMaxFuelPct')}  wear {wear}  tyres available "
              f"{[v.get(f'{w}TiresAvailable') for w in WHEELS]} sets {v.get('TireSetsAvailable')}")
        print(f"  app sees: fuel {snap.fuel_l:.2f} / {snap.fuel_capacity_l:.1f} L  tread {snap.tyre_tread_pct}  "
              f"compound {snap.tyre_compound}  new tyres left {snap.extra['new_tyres_left']}  map "
              f"{len(src.track_outline())} points {'complete' if src.track_extra()['complete'] else 'recording'}")
        unit_of = v.vars.get("Precipitation")
        print(f"  weather raw: TrackWetness {v.get('TrackWetness')}  Precipitation {v.get('Precipitation')} "
              f"(unit {unit_of.unit if unit_of else None!r}, read as {'0..100' if src._precip_pct else '0..1'})  "
              f"declared wet {v.get('WeatherDeclaredWet')}  Skies {v.get('Skies')}  TrackTempCrew "
              f"{v.get('TrackTempCrew')}  TrackTemp {v.get('TrackTemp')}  AirTemp {v.get('AirTemp')}  WindVel "
              f"{v.get('WindVel')}  -> {snap.weather}")
        idx = v.get("CarIdxTireCompound")
        print(f"  tyres: DriverTires {src._tyre_names(_dict(info.get('DriverInfo')))}  CarIdxTireCompound "
              f"{None if idx is None else list(idx[:12])}  PitSvTireCompound {v.get('PitSvTireCompound')}  "
              f"PitSvFlags {v.get('PitSvFlags')}  -> "
              f"{[(c.number, c.compound, c.compound_from) for c in snap.cars[:8]]}")
        print(f"  pit stall tyres: in stall {v.get('PlayerCarInPitStall')}  garage {v.get('IsInGarage')}  temps "
              f"{[[v.get(f'{w}tempC{s}') for s in 'LMR'] for w in WHEELS]}  -> reading "
              f"{snap.extra.get('tyre_stall')}  fittings {snap.extra.get('tyre_change')}  oval {snap.extra.get('oval')}")
        print(f"  incidents: PlayerCarMyIncidentCount {v.get('PlayerCarMyIncidentCount')}  PitRepairLeft "
              f"{v.get('PitRepairLeft')}  PitOptRepairLeft {v.get('PitOptRepairLeft')}  -> "
              f"{ {k: snap.extra.get(k) for k in ('incident_points', 'pit_repair_s', 'pit_opt_repair_s')} }")
        if polls != 0:
            time.sleep(1.0)


if __name__ == "__main__":
    try:
        _report()
    except KeyboardInterrupt:
        pass
