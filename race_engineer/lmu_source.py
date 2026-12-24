"""Le Mans Ultimate telemetry reader.

Reads the game's built-in shared memory (the "LMU_Data" mapping) and turns it into
the same `Snapshot` the simulator produces (see model.py). Standard library only.

The memory layout below is transcribed from the plugin SDK headers that ship with
the game, in `<Le Mans Ultimate>\\Support\\SharedMemoryInterface\\` (InternalsPlugin.hpp
and SharedMemoryInterface.hpp, as installed in December 2026). If a game update
changes those headers, the structures here must be updated to match; the reader
refuses to run when the mapping is smaller than it expects, and

    python -m race_engineer.lmu_source

prints the sizes and the live values it reads so they can be checked against the
game's own screens.

Requirements: Windows, and "Enable external plugins" ON in the game's settings.

How fields are interpreted (see _snapshot). Checked on the live game on 11 December
2026, at Watkins Glen in a GT3: a solo practice run, then a 45-minute race with a
rolling start and 30 GT3 cars (laps, places, fuel, energy, tread and the finish all
matched the game's results file), except where marked:
- Every car: scoring data (position, lap distance, speed, pits, lap and sector times).
  Sector times are the game's: the last lap's (mLastSector1/2, running totals) and the
  lap in progress as each sector is done (mCurSector1/2). NOT YET SEEN LIVE: when the
  game clears mCurSector1/2 for a new lap (a value equal to mLastSector1/2 is taken
  as the lap before's still showing), and the player's lap-invalid flag
  (telemetry mLapInvalidated), sent as extra["lap_invalid"]. Nor the track limits figures
  (telemetry mTrackLimitsSteps, scoring mTrackLimitsStepsPerPoint and mTrackLimitsStepsPerPenalty:
  extra["track_limits_steps"], ["track_limits_steps_per_point"], ["track_limits_steps_per_penalty"],
  limits.py); the radio log has a "limits" line each time one changes. Nor every car's mCountLapFlag
  (2: the lap counts with its time), the second word on lap validity (lapcount.py, the idea
  CrewChief's): CarSnap.lap_counts and last_lap_counts, and the best lap with a lap the game did not
  count left out.
  Lap distance is negative in the pit lane before the line; lap times are -1 when
  there is none.
- Player fuel, virtual energy, tyre wear and compound: telemetry for the player's car.
  It arrives in the garage too, not only when driving.
- Virtual energy is a 0..1 fraction (shown as %); tyre wear is the fraction of tread
  remaining (1.0 = new).
- The map is world x against z, drawn with z up: Watkins Glen comes out clockwise,
  as it is driven, so it is not mirrored.
- NOT yet seen live: a lap-limited race, a standing start, game phase 6 (below), a tyre
  change at a stop, classes other than GT3, a car without virtual energy. A pit stop with
  refuelling and a repair was seen live on 16 December 2026 at Barcelona in an LMGT3 race:
  76.8 s in the pit lane, 51.0 s stood still, 36.4 L and 45.6% energy added, the damage
  repaired, no tyres (the lap log's stop record).
- Le Mans Ultimate has no safety car and no working full-course yellow: only local yellow
  flags, which do not slow the field. So extra["full_course_yellow"] is always None ("this game
  has none": model.full_course_yellow), a yellow never makes a pit stop cheap here, and the
  undercut and cover calls stay on under one. Local yellows light up `yellow_sectors`. Game
  phase 6 is what rFactor 2 called a full-course yellow; the game can still show its message
  after a big pile-up, but no rule slows the cars. It is passed on as what the driver is
  shown and nothing more: flag "yellow" with all three sectors lit, which the screens word as
  "Yellow: sectors 1, 2, 3". (Up to 0.7.1 it was reported as a full-course yellow, and stops
  were called cheap with the field at racing speed.)
- Replays, the monitor and the AI (the idea is CrewChief's: its LMUGameStateMapper and LMUSpotter).
  A replay playing (the player's car with no live mControl: 3 is replay) is a short wait with
  REPLAY's words, so nothing is read from it (live_player). At the monitor or in the garage screen
  (mInRealtime 0) the snapshot is sent with extra["in_realtime"] False: the engineer counts no lap,
  fuel, wear or practice figure from it and the driving calls stop, while the garage's own calls,
  the pit menu, the plan and the brief go on; no car's samples go to the map then. The AI driving
  the player's car (mControl 1, extra["player_control"] "ai"): its laps are not clean ones and are
  not drawn. NOT YET SEEN LIVE: the values the game gives in a replay and at the monitor.
- The number of new tyres left comes from the game's web API (it matched the game in
  the race). Without the web API the app counts tyre changes itself against --tyre-sets.
- The session's rules (extra["session_rules"]: parse_session_rules) come from one GET of the web
  API's /rest/sessions a session, the way CrewChief reads its fuel multiplier: the fuel use and
  tyre wear multipliers, the formation laps, the race length and the tyre rules, each only from
  the game's own words for it ("2x"), never guessed. NOT YET SEEN LIVE, and not known whether an
  online server's settings show there.
- Weather (Snapshot.weather): mRaining, mMin/Avg/MaxPathWetness, mTrackTemp, mAmbientTemp,
  mDarkCloud and the size of mWind (taken as m/s), from the scoring info. Every car's tyre
  compound is read from its telemetry slot (only the two compound names). The pit menu's TIRES
  item (the compound set for the next stop) and the TireManagement screen's compound list come
  from the web API. NOT YET SEEN LIVE: rain itself, and whether other cars' slots are filled.
- The weather forecast (extra["forecast"]: parse_forecast) comes from a GET of the web API's
  /rest/sessions/weather about once a minute: each session's five points (its start, 25, 50 and 75
  percent, the finish), a chance of rain at each. Only ever said as a chance, marked as the game's
  forecast (weather.py). NOT YET SEEN LIVE: the field names are other tools' reading of the game.

The track outline is not exposed either. It is recorded from the cars' positions over
whole clean laps (from the line to the line, never near the pits: the pit exit and entry
roads are off the racing line, and mInPits is false on them), the player's laps first and
other cars' to fill in, then saved in the `tracks/` folder (marked "outline_v": 2) so the
map is there straight away next time. A map saved by an earlier version (no mark) is shown
until a new one has been drawn from clean laps, then replaced.
"""
from __future__ import annotations

import ctypes
import json
import math
import re
import sys
import threading
import time
import urllib.request
from ctypes import (Structure, c_bool, c_byte, c_char, c_double, c_float, c_long, c_short, c_size_t,
                    c_ubyte, c_uint32, c_ulong, c_ulonglong, c_ushort, c_void_p, sizeof)
from pathlib import Path

from . import brakes
from .hazards import track_place
from .lapcount import CountedLaps
from .menufuel import GALLON_L
from .model import CarSnap, Snapshot, SourceNotReady
from .stopwatch import driver_key
from .weather import FORECAST_NODES, FORECAST_SESSIONS, Weather, finite, unit

MAP_NAME = "LMU_Data"
WEB_API_PORT = 6397          # "WebUI port" in the game's UserData\player\Settings.JSON
MAX_VEHICLES = 104
MAX_PATH = 260
# Two waits that mean the session is over for good (App._wait ends a practice data run on them): the
# game closed, and the game back in its menus with no session loaded. Every LMU wait that starts
# "Waiting for Le Mans Ultimate" means the game is not there.
GONE_HEAD = "Waiting for Le Mans Ultimate"
NO_SESSION = "Le Mans Ultimate is running. Waiting for a session to load."
NO_CAR = "Session found. Waiting for your car to join it."
# A replay playing (_live_player): a short wait, like iRacing's (iracing_source.REPLAY). Nothing is read
# from it: no lap, fuel, wear, map sample or practice figure is counted, logged, learnt or said, and Main
# shows these words. The same session comes back when the replay ends (a practice data run goes on).
REPLAY = "Replay playing. Paused until you are back in the live session."

# Who drives a car (VehicleScoringInfoV01.mControl; the SDK header: "-1=nobody (shouldn't get this),
# 0=local player, 1=local AI, 2=remote, 3=replay (shouldn't get this)"). A car being driven live has 0,
# 1 or 2; the player's car with none of those is a replay playing (as CrewChief reads it).
CONTROL_PLAYER, CONTROL_AI, CONTROL_REMOTE, CONTROL_REPLAY = 0, 1, 2, 3
CONTROL_LIVE = (CONTROL_PLAYER, CONTROL_AI, CONTROL_REMOTE)
CONTROL_NAMES = {CONTROL_PLAYER: "player", CONTROL_AI: "ai", CONTROL_REMOTE: "online"}

# The track map (_Outline, _LapTrails). Only whole clean laps are drawn: a car's lap from the line to
# the line, out of the pits and the garage the whole way and for MAP_PIT_MARGIN_S either side of it (the
# pit exit and entry roads lie off the racing line, and the game counts a car out of the pits on them),
# never stopped, with no jump. Samples slower than MAP_MIN_KPH are not drawn (the pit lane limit).
OUTLINE_V = 2                # saved with a map drawn this way; a saved map without it is drawn again
MAP_MIN_KPH = 60.0
MAP_STOPPED_KPH = 20.0       # slower: stopped (in a pit box, or a spin), so the lap is not drawn
MAP_PIT_MARGIN_S = 20.0

# ScoringInfoV01.mSectorFlag index for sectors 1, 2, 3, and the values it takes.
# Checked on the live game (Watkins Glen, 11 December 2026): a car stopped in sector 2
# raised index 1 and a car crawling through sector 3 raised index 2, so the order is
# simply sector 1, 2, 3 (unlike VehicleScoringInfoV01.mSector). 11 = clear, 1 = yellow.
SECTOR_FLAG_INDEX = (0, 1, 2)
SECTOR_FLAG_YELLOW = 1
# VehicleScoringInfoV01.mSector -> the sector the car is in, 1-3: 1 in sector 1, 2 in sector 2, 0 in
# sector 3 (the order the sector ends are learnt by, _learn_sectors). Sent for the player's car as
# extra["player_sector"], the sector the local yellow call (yellows.py) looks ahead from.
CAR_SECTOR = {1: 1, 2: 2, 0: 3}

# Class names as the game reports them -> the names the screen has colours for.
CLASS_NAMES = {"hyper": "Hypercar", "hypercar": "Hypercar", "lmh": "Hypercar", "lmdh": "Hypercar",
               "lmp2": "LMP2", "lmp2_elms": "LMP2", "lmp2 elms": "LMP2", "lmp3": "LMP3",
               "gt3": "LMGT3", "lmgt3": "LMGT3", "gte": "GTE", "lmgte": "GTE"}


# -- memory layout ------------------------------------------------------------
# InternalsPlugin.hpp is compiled with #pragma pack(4); SharedMemoryInterface.hpp
# (the outer structures) with the compiler's default packing.

class _Vec3(Structure):
    _pack_ = 4
    _fields_ = [("x", c_double), ("y", c_double), ("z", c_double)]


class _Wheel(Structure):                     # TelemWheelV01
    _pack_ = 4
    _fields_ = [
        ("mSuspensionDeflection", c_double), ("mRideHeight", c_double), ("mSuspForce", c_double),
        ("mBrakeTemp", c_double), ("mBrakePressure", c_double), ("mRotation", c_double),
        ("mLateralPatchVel", c_double), ("mLongitudinalPatchVel", c_double),
        ("mLateralGroundVel", c_double), ("mLongitudinalGroundVel", c_double), ("mCamber", c_double),
        ("mLateralForce", c_double), ("mLongitudinalForce", c_double), ("mTireLoad", c_double),
        ("mGripFract", c_double), ("mPressure", c_double), ("mTemperature", c_double * 3),
        ("mWear", c_double), ("mTerrainName", c_char * 16), ("mSurfaceType", c_ubyte),
        ("mFlat", c_bool), ("mDetached", c_bool), ("mStaticUndeflectedRadius", c_ubyte),
        ("mVerticalTireDeflection", c_double), ("mWheelYLocation", c_double), ("mToe", c_double),
        ("mTireCarcassTemperature", c_double), ("mTireInnerLayerTemperature", c_double * 3),
        ("mOptimalTemp", c_float), ("mCompoundIndex", c_ubyte), ("mCompoundType", c_ubyte),
        ("mExpansion", c_ubyte * 18),
    ]


class _Telem(Structure):                     # TelemInfoV01
    _pack_ = 4
    _fields_ = [
        ("mID", c_long), ("mDeltaTime", c_double), ("mElapsedTime", c_double), ("mLapNumber", c_long),
        ("mLapStartET", c_double), ("mVehicleName", c_char * 64), ("mTrackName", c_char * 64),
        ("mPos", _Vec3), ("mLocalVel", _Vec3), ("mLocalAccel", _Vec3), ("mOri", _Vec3 * 3),
        ("mLocalRot", _Vec3), ("mLocalRotAccel", _Vec3),
        ("mGear", c_long), ("mEngineRPM", c_double), ("mEngineWaterTemp", c_double),
        ("mEngineOilTemp", c_double), ("mClutchRPM", c_double),
        ("mUnfilteredThrottle", c_double), ("mUnfilteredBrake", c_double),
        ("mUnfilteredSteering", c_double), ("mUnfilteredClutch", c_double),
        ("mFilteredThrottle", c_double), ("mFilteredBrake", c_double),
        ("mFilteredSteering", c_double), ("mFilteredClutch", c_double),
        ("mSteeringShaftTorque", c_double), ("mFront3rdDeflection", c_double),
        ("mRear3rdDeflection", c_double),
        ("mFrontWingHeight", c_double), ("mFrontRideHeight", c_double), ("mRearRideHeight", c_double),
        ("mDrag", c_double), ("mFrontDownforce", c_double), ("mRearDownforce", c_double),
        ("mFuel", c_double), ("mEngineMaxRPM", c_double), ("mScheduledStops", c_ubyte),
        ("mOverheating", c_bool), ("mDetached", c_bool), ("mHeadlights", c_bool),
        ("mDentSeverity", c_ubyte * 8), ("mLastImpactET", c_double),
        ("mLastImpactMagnitude", c_double), ("mLastImpactPos", _Vec3),
        ("mEngineTorque", c_double), ("mCurrentSector", c_long), ("mSpeedLimiter", c_ubyte),
        ("mMaxGears", c_ubyte), ("mFrontTireCompoundIndex", c_ubyte),
        ("mRearTireCompoundIndex", c_ubyte), ("mFuelCapacity", c_double),
        ("mFrontFlapActivated", c_ubyte), ("mRearFlapActivated", c_ubyte),
        ("mRearFlapLegalStatus", c_ubyte), ("mIgnitionStarter", c_ubyte),
        ("mFrontTireCompoundName", c_char * 18), ("mRearTireCompoundName", c_char * 18),
        ("mSpeedLimiterAvailable", c_ubyte), ("mAntiStallActivated", c_ubyte),
        ("mUnused", c_ubyte * 2), ("mVisualSteeringWheelRange", c_float),
        ("mRearBrakeBias", c_double), ("mTurboBoostPressure", c_double),
        ("mPhysicsToGraphicsOffset", c_float * 3), ("mPhysicalSteeringWheelRange", c_float),
        ("mDeltaBest", c_double), ("mBatteryChargeFraction", c_double),
        ("mElectricBoostMotorTorque", c_double), ("mElectricBoostMotorRPM", c_double),
        ("mElectricBoostMotorTemperature", c_double), ("mElectricBoostWaterTemperature", c_double),
        ("mElectricBoostMotorState", c_ubyte), ("mLapInvalidated", c_bool), ("mABSActive", c_bool),
        ("mTCActive", c_bool), ("mSpeedLimiterActive", c_bool), ("mWiperState", c_ubyte),
        ("mTC", c_ubyte), ("mTCMax", c_ubyte), ("mTCSlip", c_ubyte), ("mTCSlipMax", c_ubyte),
        ("mTCCut", c_ubyte), ("mTCCutMax", c_ubyte), ("mABS", c_ubyte), ("mABSMax", c_ubyte),
        ("mMotorMap", c_ubyte), ("mMotorMapMax", c_ubyte), ("mMigration", c_ubyte),
        ("mMigrationMax", c_ubyte), ("mFrontAntiSway", c_ubyte), ("mFrontAntiSwayMax", c_ubyte),
        ("mRearAntiSway", c_ubyte), ("mRearAntiSwayMax", c_ubyte),
        ("mLiftAndCoastProgress", c_ubyte), ("mTrackLimitsSteps", c_ubyte),
        ("mRegen", c_float), ("mSoC", c_float), ("mVirtualEnergy", c_float),
        ("mTimeGapCarAhead", c_float), ("mTimeGapCarBehind", c_float),
        ("mTimeGapPlaceAhead", c_float), ("mTimeGapPlaceBehind", c_float),
        ("mVehicleModel", c_char * 30), ("mVehicleClass", c_ubyte), ("mVehicleChampionship", c_ubyte),
        ("mExpansion", c_ubyte * 20),
        ("mWheel", _Wheel * 4),              # front left, front right, rear left, rear right
    ]


class _VehScoring(Structure):                # VehicleScoringInfoV01
    _pack_ = 4
    _fields_ = [
        ("mID", c_long), ("mDriverName", c_char * 32), ("mVehicleName", c_char * 64),
        ("mTotalLaps", c_short), ("mSector", c_byte), ("mFinishStatus", c_byte),
        ("mLapDist", c_double), ("mPathLateral", c_double), ("mTrackEdge", c_double),
        ("mBestSector1", c_double), ("mBestSector2", c_double), ("mBestLapTime", c_double),
        ("mLastSector1", c_double), ("mLastSector2", c_double), ("mLastLapTime", c_double),
        ("mCurSector1", c_double), ("mCurSector2", c_double),
        ("mNumPitstops", c_short), ("mNumPenalties", c_short), ("mIsPlayer", c_bool),
        ("mControl", c_byte), ("mInPits", c_bool), ("mPlace", c_ubyte), ("mVehicleClass", c_char * 32),
        ("mTimeBehindNext", c_double), ("mLapsBehindNext", c_long),
        ("mTimeBehindLeader", c_double), ("mLapsBehindLeader", c_long), ("mLapStartET", c_double),
        ("mPos", _Vec3), ("mLocalVel", _Vec3), ("mLocalAccel", _Vec3), ("mOri", _Vec3 * 3),
        ("mLocalRot", _Vec3), ("mLocalRotAccel", _Vec3),
        ("mHeadlights", c_ubyte), ("mPitState", c_ubyte), ("mServerScored", c_ubyte),
        ("mIndividualPhase", c_ubyte), ("mQualification", c_long),
        ("mTimeIntoLap", c_double), ("mEstimatedLapTime", c_double), ("mPitGroup", c_char * 24),
        ("mFlag", c_ubyte), ("mUnderYellow", c_bool), ("mCountLapFlag", c_ubyte),
        ("mInGarageStall", c_bool), ("mUpgradePack", c_ubyte * 16), ("mPitLapDist", c_float),
        ("mBestLapSector1", c_float), ("mBestLapSector2", c_float), ("mSteamID", c_ulonglong),
        ("mVehFilename", c_char * 32), ("mAttackMode", c_short), ("mFuelFraction", c_ubyte),
        ("mDRSState", c_bool), ("mExpansion", c_ubyte * 4),
    ]


class _Scoring(Structure):                   # ScoringInfoV01
    _pack_ = 4
    _fields_ = [
        ("mTrackName", c_char * 64), ("mSession", c_long), ("mCurrentET", c_double),
        ("mEndET", c_double), ("mMaxLaps", c_long), ("mLapDist", c_double),
        ("mResultsStream", c_void_p), ("mNumVehicles", c_long),
        ("mGamePhase", c_ubyte), ("mYellowFlagState", c_byte), ("mSectorFlag", c_byte * 3),
        ("mStartLight", c_ubyte), ("mNumRedLights", c_ubyte), ("mInRealtime", c_bool),
        ("mPlayerName", c_char * 32), ("mPlrFileName", c_char * 64),
        ("mDarkCloud", c_double), ("mRaining", c_double), ("mAmbientTemp", c_double),
        ("mTrackTemp", c_double), ("mWind", _Vec3), ("mMinPathWetness", c_double),
        ("mMaxPathWetness", c_double),
        ("mGameMode", c_ubyte), ("mIsPasswordProtected", c_bool), ("mServerPort", c_ushort),
        ("mServerPublicIP", c_ulong), ("mMaxPlayers", c_long), ("mServerName", c_char * 32),
        ("mStartET", c_float), ("mAvgPathWetness", c_double),
        ("mSessionTimeRemaining", c_float), ("mTimeOfDay", c_float), ("mIsFixedSetup", c_bool),
        ("mTrackGripLevel", c_ubyte), ("mCloudCoverage", c_ubyte),
        ("mTrackLimitsStepsPerPenalty", c_ubyte), ("mTrackLimitsStepsPerPoint", c_ubyte),
        ("mExpansion", c_ubyte * 187), ("mVehicle", c_void_p),
    ]


class _AppState(Structure):                  # ApplicationStateV01
    _pack_ = 4
    _fields_ = [
        ("mAppWindow", c_void_p), ("mWidth", c_ulong), ("mHeight", c_ulong),
        ("mRefreshRate", c_ulong), ("mWindowed", c_ulong), ("mOptionsLocation", c_ubyte),
        ("mOptionsPage", c_char * 31), ("mExpansion", c_ubyte * 204),
    ]


class _Generic(Structure):                   # SharedMemoryGeneric
    _fields_ = [("events", c_uint32 * 16), ("gameVersion", c_long), ("FFBTorque", c_float),
                ("appInfo", _AppState)]


class _Paths(Structure):                     # SharedMemoryPathData
    _fields_ = [("userData", c_char * MAX_PATH), ("customVariables", c_char * MAX_PATH),
                ("stewardResults", c_char * MAX_PATH), ("playerProfile", c_char * MAX_PATH),
                ("pluginsFolder", c_char * MAX_PATH)]


class _ScoringData(Structure):               # SharedMemoryScoringData
    _fields_ = [("scoringInfo", _Scoring), ("scoringStreamSize", c_size_t),
                ("vehScoringInfo", _VehScoring * MAX_VEHICLES), ("scoringStream", c_char * 65536)]


class _TelemetryData(Structure):             # SharedMemoryTelemetryData
    _fields_ = [("activeVehicles", c_ubyte), ("playerVehicleIdx", c_ubyte),
                ("playerHasVehicle", c_bool), ("telemInfo", _Telem * MAX_VEHICLES)]


class _Layout(Structure):                    # SharedMemoryLayout / SharedMemoryObjectOut
    _fields_ = [("generic", _Generic), ("paths", _Paths), ("scoring", _ScoringData),
                ("telemetry", _TelemetryData)]


def _celsius(k: float) -> float | None:
    """A temperature the game gives in kelvin, in C (None when it is not a sensible tyre temperature)."""
    if not math.isfinite(k):
        return None
    c = k - 273.15 if k > 150.0 else k          # guarded in case a build sends C
    return round(c, 1) if -30.0 < c < 250.0 else None


def _mean_c(points) -> float | None:
    """The mean of a tyre's points (kelvin), in C; None when none is a sensible temperature. A
    point of exactly 0 is one the game did not fill: left out, so it cannot drag a hot tyre's mean
    down to "cold"."""
    pts = [_celsius(float(x)) for x in points if float(x) != 0.0]
    pts = [x for x in pts if x is not None]
    return round(sum(pts) / len(pts), 1) if pts else None


def _kelvin(k) -> float | None:
    """A point the game filled (kelvin): finite and over 0, else None (not given)."""
    try:
        k = float(k)
    except (TypeError, ValueError):
        return None
    return k if math.isfinite(k) and k > 0.0 else None


def _point_c(inner, carcass, surface) -> tuple[float | None, str | None]:
    """One of a tyre's three points (C) and what it was made from: the inner layer averaged with the
    carcass when both are given ("inner_carcass"), else the surface ("surface"), else (None, None)."""
    if inner is not None and carcass is not None:
        c = _celsius((inner + carcass) / 2.0)
        if c is not None:
            return c, "inner_carcass"
    if surface is not None:
        c = _celsius(surface)
        if c is not None:
            return c, "surface"
    return None, None


def tyre_temps(wheels) -> dict:
    """The tyre temperatures, lists FL FR RL RR in C (each None when the game does not give it).

    "tyre_temps_c" is THE tyre temperature every judgement, spoken figure and screen figure uses
    (radio.py), worked out as CrewChief works out Le Mans Ultimate's: at each of a tyre's three
    points (mTireInnerLayerTemperature[i]) the inner layer averaged with the carcass
    (mTireCarcassTemperature), else, where either is not given (0, NaN, infinite), that point's
    surface (mTemperature[i]); the tyre's figure is the mean of its points. "tyre_temps_from" says
    what it was made from: "inner_carcass" (every point), "surface" (every point) or "mixed". Each
    layer is kept as data: "tyre_inner_c" (the mean of the inner layer's three points),
    "tyre_carcass_c", "tyre_surface_c" (the mean of the surface's three), and "tyre_optimal_c" the
    game's optimal temperature (kept for the log, never used to judge: radio.temp_limits).

    Not the surface alone: at Interlagos on 22 December 2026 (LMGT3, race pace) the game's Tyres
    screen showed 84, 89, 73 and 76 C, all green, the inner layer read 73 to 77 and the carcass 75 to
    77, while the surface read only 50 to 70 (the rears 50 to 55 all session) and every tyre was
    called cold on it."""
    surface, carcass, inner, optimal, figure = [], [], [], [], []
    made: set = set()
    for w in wheels:
        surf_pts = list(w.mTemperature)
        inner_pts = list(getattr(w, "mTireInnerLayerTemperature", ()) or ())
        carc = _kelvin(w.mTireCarcassTemperature)
        surface.append(_mean_c(surf_pts))
        carcass.append(_celsius(carc) if carc is not None else None)
        inner.append(_mean_c(inner_pts))
        opt = _celsius(float(w.mOptimalTemp))
        optimal.append(opt if opt is not None and 30.0 <= opt <= 160.0 else None)
        pts = []
        for i in range(3):
            c, src = _point_c(_kelvin(inner_pts[i]) if i < len(inner_pts) else None, carc,
                              _kelvin(surf_pts[i]) if i < len(surf_pts) else None)
            if c is not None:
                pts.append(c)
                made.add(src)
        figure.append(round(sum(pts) / len(pts), 1) if pts else None)
    keep = lambda xs: xs if all(x is not None for x in xs) and any(x > 0 for x in xs) else None  # noqa: E731
    temps = keep(figure) if len(figure) == 4 else None
    return {"tyre_inner_c": keep(inner), "tyre_carcass_c": keep(carcass), "tyre_surface_c": keep(surface),
            "tyre_optimal_c": optimal if all(x is not None for x in optimal) else None,
            "tyre_temps_c": temps,
            "tyre_temps_from": None if temps is None else made.pop() if len(made) == 1 else "mixed"}


def brake_temps(wheels) -> list[float] | None:
    """The brake temperatures (brakes.py), FL FR RL RR in C, from each wheel's mBrakeTemp, which the
    game gives in kelvin (as CrewChief V4's LMU mapper reads it: 273.15 taken off). None unless all
    four are given (finite, over 0 K) and make sense (brakes.SANE_C). NOT YET SEEN LIVE."""
    out = []
    for w in wheels:
        k = _kelvin(w.mBrakeTemp)
        if k is None:
            return None
        out.append(round(k - 273.15, 1))
    return out if len(out) == 4 and brakes.four(out) is not None else None

_PENALTY_TAG = re.compile(r"<Penalty\b([^>]*)>")
_ATTR = re.compile(r'(\w+)="([^"]*)"')
PENALTY_KINDS = {"drive thru": "drive-through", "drive through": "drive-through", "stop/go": "stop-go",
                 "stop go": "stop-go", "stop and go": "stop-go", "stop & go": "stop-go"}


def parse_penalties(text: str, car_id: int) -> list[tuple]:
    """The penalties given to car `car_id` in results lines, as the game writes them in its results
    file: <Penalty Driver=".." ID="29" Penalty="Drive Thru" Time="0" Laps="0" Reason="Speeding" ...>.
    Returns [(kind, reason, stop-and-go seconds or None), ...]; kind "drive-through", "stop-go" or
    None (another kind). Lines saying a penalty was served have no Penalty attribute: left out.
    Names are never kept: the car is matched by its id."""
    out = []
    for m in _PENALTY_TAG.finditer(text or ""):
        attrs = dict(_ATTR.findall(m.group(1)))
        if "Penalty" not in attrs or attrs.get("ID") != str(car_id):
            continue
        kind = PENALTY_KINDS.get(attrs["Penalty"].strip().lower())
        try:
            secs = float(attrs.get("Time") or 0) or None
        except ValueError:
            secs = None
        out.append((kind, attrs.get("Reason", "").strip() or None, secs if kind == "stop-go" else None))
    return out


_OFF_SCORING = _Layout.scoring.offset
_SCORING_BYTES = _ScoringData.scoringStream.offset          # scoring info + every vehicle
_OFF_TELEMETRY = _Layout.telemetry.offset
_OFF_TELEM_ARRAY = _OFF_TELEMETRY + _TelemetryData.telemInfo.offset


# -- reading the mapping ------------------------------------------------------

class _Mbi(Structure):                       # MEMORY_BASIC_INFORMATION
    _fields_ = [("BaseAddress", c_void_p), ("AllocationBase", c_void_p), ("AllocationProtect", c_ulong),
                ("PartitionId", c_ushort), ("RegionSize", c_size_t), ("State", c_ulong),
                ("Protect", c_ulong), ("Type", c_ulong)]


_FILE_MAP_READ = 0x0004
_win = None


def _api():
    global _win
    if _win is None:
        if sys.platform != "win32":
            raise SourceNotReady("The Le Mans Ultimate reader only works on Windows, on the PC running the game.")
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenFileMappingW.restype = c_void_p
        k32.OpenFileMappingW.argtypes = [c_ulong, ctypes.c_int, ctypes.c_wchar_p]
        k32.MapViewOfFile.restype = c_void_p
        k32.MapViewOfFile.argtypes = [c_void_p, c_ulong, c_ulong, c_ulong, c_size_t]
        k32.UnmapViewOfFile.argtypes = [c_void_p]
        k32.CloseHandle.argtypes = [c_void_p]
        k32.VirtualQuery.restype = c_size_t
        k32.VirtualQuery.argtypes = [c_void_p, ctypes.POINTER(_Mbi), c_size_t]
        u32 = ctypes.WinDLL("user32")
        u32.IsWindow.argtypes = [c_void_p]
        _win = (k32, u32)
    return _win


def _stable(addr: int, size: int, tries: int = 4) -> bytes:
    """Copy a block the game may be rewriting: accept it once two copies in a row agree.

    The reader never takes the game's shared-memory lock, so it cannot stall the game.
    """
    a = ctypes.string_at(addr, size)
    for _ in range(tries):
        b = ctypes.string_at(addr, size)
        if a == b:
            break
        a = b
    return a


def read_raw(map_name: str = MAP_NAME):
    """One consistent copy of what the game publishes: (generic, scoring data, player telemetry,
    mapping size, every car's telemetry slot in short). Player telemetry is None when the game has
    none for the player's car; the slots are {slot id: {"compound", "wear", "dents", "model"}} for
    the telemetry slots found (_slots)."""
    k32, u32 = _api()
    handle = k32.OpenFileMappingW(_FILE_MAP_READ, 0, map_name)
    if not handle:
        raise SourceNotReady('Waiting for Le Mans Ultimate. Start the game (with "Enable external '
                             'plugins" on in its settings).')
    view = None
    try:
        view = k32.MapViewOfFile(handle, _FILE_MAP_READ, 0, 0, 0)
        if not view:
            raise SourceNotReady("Could not read Le Mans Ultimate's shared memory "
                                 f"(Windows error {ctypes.get_last_error()}).")
        mbi = _Mbi()
        k32.VirtualQuery(view, ctypes.byref(mbi), sizeof(mbi))
        if mbi.RegionSize < sizeof(_Layout):
            raise SourceNotReady(
                f"Le Mans Ultimate's shared memory is {mbi.RegionSize} bytes but this reader expects "
                f"{sizeof(_Layout)}. A game update has probably changed the layout: lmu_source.py "
                "needs updating from the game's Support\\SharedMemoryInterface headers.")
        generic = _Generic.from_buffer_copy(ctypes.string_at(view, sizeof(_Generic)))
        hwnd = generic.appInfo.mAppWindow
        if hwnd and not u32.IsWindow(hwnd):      # another app is keeping a closed game's memory alive
            raise SourceNotReady("Waiting for Le Mans Ultimate. The game has been closed.")
        raw = _stable(view + _OFF_SCORING, _SCORING_BYTES)
        scoring = _ScoringData.from_buffer_copy(raw + bytes(sizeof(_ScoringData) - len(raw)))
        # The results lines the game added since its last scoring update (penalties among them).
        size = scoring.scoringStreamSize
        scoring.stream_text = ctypes.string_at(view + _OFF_SCORING + _ScoringData.scoringStream.offset,
                                               min(int(size), 65536)).decode("latin-1", "replace") \
            if 0 < size else ""
        info = scoring.scoringInfo
        telem = None
        compounds: dict[int, dict] = {}
        count = info.mNumVehicles
        if 0 < count <= MAX_VEHICLES:
            player = next((scoring.vehScoringInfo[i].mID for i in range(count)
                           if scoring.vehScoringInfo[i].mIsPlayer), None)
            if player is not None:
                telem = _player_telemetry(view, player)
            compounds = _slots(view)
        return generic, scoring, telem, mbi.RegionSize, compounds
    finally:
        if view:
            k32.UnmapViewOfFile(view)
        k32.CloseHandle(handle)


def _player_telemetry(view: int, player_id: int) -> _Telem | None:
    active, idx, _has = ctypes.string_at(view + _OFF_TELEMETRY, 3)
    slots = [idx] if idx < MAX_VEHICLES else []
    slots += [i for i in range(min(active, MAX_VEHICLES)) if i != idx]
    for i in slots:                              # the game says which slot; check, then search
        addr = view + _OFF_TELEM_ARRAY + i * sizeof(_Telem)
        if c_long.from_address(addr).value != player_id:
            continue
        telem = _Telem.from_buffer_copy(_stable(addr, sizeof(_Telem)))
        if telem.mID == player_id:
            return telem
    return None


_OFF_FRONT_COMPOUND = _Telem.mFrontTireCompoundName.offset
_OFF_REAR_COMPOUND = _Telem.mRearTireCompoundName.offset


def compound_name(front: str, rear: str) -> str | None:
    """'Medium', or 'Medium / Wet' when the front and rear differ; None when there is none."""
    front, rear = front.strip(), rear.strip()
    if front.upper() in ("N/A", "-"):
        front = ""
    if rear.upper() in ("N/A", "-"):
        rear = ""
    return (front if front == rear or not rear else f"{front} / {rear}" if front else rear) or None


_OFF_WHEELS = _Telem.mWheel.offset
_OFF_WEAR = _Wheel.mWear.offset
_OFF_DENTS = _Telem.mDentSeverity.offset
_OFF_MODEL = _Telem.mVehicleModel.offset


def _slots(view: int) -> dict[int, dict]:
    """Every car's telemetry slot in short, for all active cars: the compound names, each wheel's wear
    (1 = new), the dent points and the car's model. Only those pieces are read, not whole telemetry
    blocks. NOT YET SEEN LIVE whether the game fills the other cars' slots (offline or online): an
    empty slot gives nothing for that car (wear all 0 is taken as not known: stopwatch.readings)."""
    active = ctypes.string_at(view + _OFF_TELEMETRY, 1)[0]
    out: dict[int, dict] = {}
    for i in range(min(active, MAX_VEHICLES)):
        addr = view + _OFF_TELEM_ARRAY + i * sizeof(_Telem)
        slot = c_long.from_address(addr).value
        front = _text(_stable(addr + _OFF_FRONT_COMPOUND, 18).split(b"\0", 1)[0])
        rear = _text(_stable(addr + _OFF_REAR_COMPOUND, 18).split(b"\0", 1)[0])
        wheels = _stable(addr + _OFF_WHEELS, 4 * sizeof(_Wheel))
        wear = [c_double.from_buffer_copy(wheels, w * sizeof(_Wheel) + _OFF_WEAR).value for w in range(4)]
        dents = sum(_stable(addr + _OFF_DENTS, 8))
        model = _text(_stable(addr + _OFF_MODEL, 30).split(b"\0", 1)[0])
        if c_long.from_address(addr).value != slot:
            continue                             # the slot changed hands while it was read
        ok = all(math.isfinite(w) and 0.0 <= w <= 1.5 for w in wear) and any(w > 0 for w in wear)
        out[slot] = {"compound": compound_name(front, rear), "wear": [round(w, 4) for w in wear] if ok else None,
                     "dents": dents if ok or model else None, "model": model or None}
    return out


def _compounds(view: int) -> dict[int, str]:
    """Every car's compound name, from the telemetry slots (_slots): {slot id: name}."""
    return {k: v["compound"] for k, v in _slots(view).items() if v.get("compound")}


# An item's body holds no "<" (one line each): no scan to the end of the text for every unclosed tag.
_STREAM_ITEM = re.compile(r"<(\w+)\b([^<>]*?)(?:/>|>([^<]*)</\1>)")
_CONTACT = re.compile(r"\((\d+)\) reported contact \((\d+(?:\.\d+)?)\)(?:[^()]*?with another vehicle[^()]*\((\d+)\))?", re.I)
_DAMAGE = re.compile(r"\((\d+)\) reports? new (suspension|engine) damage", re.I)


def parse_stream(text: str, et: float | None = None) -> list[dict]:
    """The message stream's lines (the results lines the game added since its last scoring update),
    as events by the car's slot number in brackets, never by the name (some online names are all
    lower case), and the names dropped as each line is parsed:
      {"kind": "contact", "car", "other" (None when not named), "force", "et"},
      {"kind": "damage", "car", "part" ("suspension" or "engine"), "et"},
      {"kind": "penalty", "car", "penalty" (lmu_source.PENALTY_KINDS, else None), "s" (stop-go
       seconds), "et"} for a penalty given (a served line has no Penalty attribute: left out).
    `et`: the scoring update's time, for a line with no time of its own (the same lines read twice
    between two scoring updates are then told apart: stopwatch.FieldStops.stream dedupes them).
    NOT YET SEEN LIVE: the lines are written as the game's results file has them."""
    out: list[dict] = []

    def when_of(attrs: dict) -> float | None:
        try:
            return float(attrs["et"]) if "et" in attrs else et
        except ValueError:
            return et

    for m in _PENALTY_TAG.finditer(text or ""):
        attrs = dict(_ATTR.findall(m.group(1)))
        if "Penalty" not in attrs or not attrs.get("ID", "").isdigit():
            continue
        kind = PENALTY_KINDS.get(attrs["Penalty"].strip().lower())
        try:
            secs = float(attrs.get("Time") or 0) or None
        except ValueError:
            secs = None
        out.append({"kind": "penalty", "car": int(attrs["ID"]), "penalty": kind,
                    "s": secs if kind == "stop-go" else None, "et": when_of(attrs)})
    items = [m for m in _STREAM_ITEM.finditer(text or "") if m.group(1) != "Penalty"]
    pieces = [(dict(_ATTR.findall(m.group(2) or "")), m.group(3) or "") for m in items] if items \
        else [({}, line) for line in (text or "").splitlines() if "<Penalty" not in line]
    for attrs, body in pieces:
        when = when_of(attrs)
        for m in _CONTACT.finditer(body):
            try:
                force = float(m.group(2))
            except ValueError:
                continue
            out.append({"kind": "contact", "car": int(m.group(1)), "other": int(m.group(3)) if m.group(3) else None,
                        "force": force, "et": when})
        for m in _DAMAGE.finditer(body):
            out.append({"kind": "damage", "car": int(m.group(1)), "part": m.group(2).lower(), "et": when})
    return out


def safe_stream(text: str, et: float | None = None) -> list[dict]:
    """parse_stream, never failing the poll: a line the parser cannot read gives no events at all
    (the stream's format is not yet seen live)."""
    try:
        return parse_stream(text, et)
    except Exception:                    # noqa: BLE001 (a snapshot without the stream, never none)
        return []


# -- helpers ------------------------------------------------------------------

def _text(raw: bytes) -> str:
    try:
        return raw.decode("utf-8").strip()
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace").strip()


def _positive(v: float) -> float | None:
    return v if math.isfinite(v) and v > 0 else None


def game_gap(laps, secs, place: int, to_leader: bool) -> tuple[int, float] | None:
    """The game's own timing gap for one car (mLapsBehindLeader and mTimeBehindLeader, or
    mLapsBehindNext and mTimeBehindNext): (whole laps, seconds), or None when it is no figure to go on.

    The overall leader is (0, 0.0) behind itself and has nobody ahead (None). Any other car 0 laps and
    0.0 s (or less) behind is a figure the game has not filled (before the start, a moment after a
    session change), not two cars level; a figure that is not a number, below 0 or absurd is none.
    Read in a race only: outside one the gaps are best-lap differences (engineer._rows). The idea
    comes from CrewChief, which uses the game's gap ahead in a single-class Le Mans Ultimate race on
    the same lap; NOT YET SEEN LIVE how often the game refreshes these figures."""
    try:
        laps, secs = int(laps), float(secs)
    except (TypeError, ValueError, OverflowError):
        return None
    if place <= 1:
        return (0, 0.0) if to_leader else None
    if not math.isfinite(secs) or secs < 0.0 or secs > 86400.0 or not 0 <= laps < 10000:
        return None
    if laps == 0 and secs <= 0.0:
        return None
    return laps, secs


def _slug(name: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else "-" for ch in name).strip("-") or "unknown-track"


def live_player(vehicles: list) -> _VehScoring:
    """The player's car as it is driven live (mIsPlayer, with mControl 0, 1 or 2: the player, the AI
    or a remote driver). SourceNotReady(REPLAY) when a replay is playing: the player's car is there with
    no live control value (3 = replay, or -1), or no car is the player's and every car is driven by the
    replay. SourceNotReady(NO_CAR) when no car is the player's yet.

    The rule is CrewChief's (LMUGameStateMapper.cs: a player or leader with no live control is a
    replay, and nothing is read from it), written afresh here. NOT YET SEEN LIVE: the values Le Mans
    Ultimate gives while one of its replays plays."""
    players = [v for v in vehicles if v.mIsPlayer]
    me = next((v for v in players if int(v.mControl) in CONTROL_LIVE), None)
    if me is not None:
        return me
    if players or (vehicles and all(int(v.mControl) == CONTROL_REPLAY for v in vehicles)):
        raise SourceNotReady(REPLAY)
    raise SourceNotReady(NO_CAR)


def class_name(raw: str) -> str:
    return CLASS_NAMES.get(raw.strip().lower(), raw.strip() or "Unknown")


def car_number(vehicle_name: str, fallback) -> str:
    """Shared memory has no number field; entries are named like 'Team Name 2025 #51:LM'.

    The number in the name wins, because that is the one painted on the car: for a
    custom team the web API gives a different one (77 for a car named #397). The
    fallback (the web API's number, else the slot id) is for names without one.
    """
    m = re.search(r"#\s*(\d{1,4})", vehicle_name)
    return m.group(1) if m else str(fallback)


# -- the game's local web API ---------------------------------------------------
# Extras that are not in shared memory. Everything here is optional: if the API is
# unreachable the app carries on with what shared memory provides.

def parse_standings(data) -> dict[int, str]:
    """/rest/watch/standings -> {slot id: car number as the game shows it}."""
    out = {}
    for car in data if isinstance(data, list) else []:
        number = str(car.get("carNumber") or "").strip()
        if number and isinstance(car.get("slotID"), int):
            out[car["slotID"]] = number
    return out


def parse_standings_fields(data) -> list[str] | None:
    """/rest/watch/standings -> the names of the fields it gives for each car (the names only, never
    the values: no driver's name is kept), for the stops file's header: whether it carries fuel is
    not assumed (stopwatch.py)."""
    if not isinstance(data, list):
        return None
    keys = sorted({str(k)[:40] for car in data if isinstance(car, dict) for k in car})
    return keys[:80] or None


def parse_new_tyres(data) -> int | None:
    """/rest/garage/UIScreen/TireManagement -> unused tyres left in the allocation (single tyres)."""
    try:
        n = data["tireInventory"]["newTires"]
    except (KeyError, TypeError):
        return None
    return int(n) if isinstance(n, (int, float)) and n >= 0 else None


def parse_pit_times(data) -> dict | None:
    """/rest/garage/UIScreen/RepairAndRefuel -> the game's own pit timing, in the terms plans.py uses.

    Fuel and virtual energy go in at the same time; a tyre change is added on top
    (the game marks fuel and energy as concurrent and tyres as not).
    """
    try:
        t = data["pitStopTimes"]["times"]
        rate, ve_rate, tyres = float(t["FuelFillRate"]), float(t["virtualEnergyFillRate"]), float(t["FourTireChange"])
        fixed = float(t.get("FuelInsert", 0.0)) + float(t.get("FuelRemove", 0.0))
    except (KeyError, TypeError, ValueError):
        return None
    if not (0.1 <= rate <= 50 and 0 <= fixed <= 60 and 0 < tyres <= 120):
        return None
    out = {"refuel_l_per_s": rate, "stationary_s": fixed, "tyre_change_s": tyres}
    if 0.0005 <= ve_rate <= 1.0:
        out["energy_pct_per_s"] = ve_rate * 100.0
    return out


def parse_menu_stop(data) -> float | None:
    """/rest/strategy/pitstop-estimate -> seconds stopped for the pit menu as it is set now."""
    total = data.get("total") if isinstance(data, dict) else None
    return float(total) if isinstance(total, (int, float)) and 0 <= total < 3600 else None


def parse_menu_repair(data) -> float | None:
    """/rest/strategy/pitstop-estimate -> seconds the damage repair adds to the stop as the pit menu is
    set now (its `damage` part). 0 when there is nothing to repair (or the menu says not to), so a
    finished repair replaces the old figure. An estimate that gives a total and no damage part at
    all (or a null one) is 0 too: the game leaves the part out with nothing to repair (captured with
    no damage on the car: {"fuel", "tires", "total", "ve"}), and the web API keeps a value until a
    new one comes, so a part that drops out after the repair would otherwise leave the old seconds
    in place for FETCHES' 20 s. None for an answer with neither (or a part that is not a number of
    seconds). NOT
    YET SEEN LIVE with damage on the car: the snapshot gives it (extra "pit_repair_s") whenever it is
    not None, 0 included."""
    if not isinstance(data, dict):
        return None
    value = data.get("damage")
    if value is None and parse_menu_stop(data) is not None:
        return 0.0                               # a total with no damage part: nothing to repair
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value) if 0 <= value < 3600 else None


WEAR_PARTS = ("aero", "suspension", "brakes")


def _wear_value(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v < 1e6:
        return None
    return float(v)


def _wear_four(v) -> list[float] | None:
    """Four corners in FL FR RL RR order, from a list of four or a {"FL", "FR", "RL", "RR"} object;
    None unless all four are numbers the app can show."""
    if isinstance(v, dict):
        v = [v.get(k) for k in ("FL", "FR", "RL", "RR")]
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        return None
    out = [_wear_value(x) for x in v]
    return None if None in out else out


def parse_wearables(data) -> dict | None:
    """/rest/garage/UIScreen/RepairAndRefuel -> the car's condition as the screen's `wearables` give
    it: {"aero": one figure (wearables.body.aero), "suspension": [FL, FR, RL, RR], "brakes": [FL, FR,
    RL, RR]}, each None when the game does not give it (or gives something that is not a number);
    None when it gives none of them. The figures are the game's own, as they come: their scale (and
    which way is worse) is NOT KNOWN, so they are never turned into a percentage or a verdict. Not
    yet captured from the game: the field names come from other tools' notes on the same screen."""
    w = data.get("wearables") if isinstance(data, dict) else None
    if not isinstance(w, dict):
        return None
    body = w.get("body")
    out = {"aero": _wear_value(body.get("aero")) if isinstance(body, dict) else None,
           "suspension": _wear_four(w.get("suspension")), "brakes": _wear_four(w.get("brakes"))}
    return out if any(out[k] is not None for k in WEAR_PARTS) else None


def parse_pit_estimate(data) -> dict | None:
    """/rest/strategy/pitstop-estimate -> its parts as the game gives them: {"total", "fuel", "ve",
    "tires", "damage", "driverSwap"}, each a number of seconds (a part it does not give is left
    out). None without a total. The stop time stood still is worked out from it in stoptime.py
    (game_stop): the total, and the repair it holds. Captured with no damage on the car:
    {"fuel", "tires", "total", "ve"}. Seen live with damage once, at Barcelona on 16 December 2026
    (LMU, LMGT3, 3 dents): the total the app read at the pit entry was 18.2 s and held no repair;
    the stop repaired the car and stood 51.0 s, 33 s longer. Whether the menu was set to repair at
    that moment is not known (the driver's screen showed "Repair Body (30s)" and 48.2 s in all).
    Both are handled (the repair is taken from the menu's DAMAGE text, "Repair Body (30s)", when
    the estimate has no damage part above 0, and a total that holds it is not given it twice)."""
    if not isinstance(data, dict):
        return None
    out = {}
    for key in ("total", "fuel", "ve", "tires", "damage", "driverSwap"):
        v = data.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v < 3600:
            out[key] = float(v)
    return out if "total" in out else None


def parse_menu_repair_text(data) -> dict | None:
    """/rest/garage/PitMenu/receivePitMenu -> the seconds the DAMAGE item's setting says the repair
    takes, from its text ("Repair Body (30s)" -> 30.0, as the game's pit menu showed it with damage
    on the car on 16 December 2026; "Do Not Repair" -> 0.0): {"s": seconds, or None when the text
    gives none}. None with no DAMAGE item. A dict, so a setting with no seconds in it replaces an
    earlier figure (the web API keeps a value until a new one comes)."""
    from .stoptime import menu_repair_text_s
    for item in _menu_items(data) or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip().upper() == "DAMAGE:":
            text = _setting_text(item)
            if text is None:
                return None
            if re.search(r"\bnot\b", text.lower()):
                return {"s": 0.0}
            return {"s": menu_repair_text_s(text)}
    return None


def _setting_text(item: dict) -> str | None:
    """The text of a pit-menu item's current setting. `currentSetting` is an index into its
    settings; the value is read from that setting's text, never worked out from the index."""
    settings, i = item.get("settings"), item.get("currentSetting")
    if not isinstance(settings, list) or not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(settings):
        return None
    text = settings[i].get("text") if isinstance(settings[i], dict) else None
    return text if isinstance(text, str) else None


def _ratio(text: str | None) -> float | None:
    """'0.96' -> 0.96."""
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*$", text or "")
    value = float(m.group(1)) if m else None
    return value if value is not None and 0.0 < value <= 5.0 else None


def parse_pit_menu(data) -> dict | None:
    """/rest/garage/PitMenu/receivePitMenu -> what the pit menu is set to, for the fuel ratio.

    A car with virtual energy (the GT3) has 'VIRTUAL ENERGY:' (settings '0% 0 laps' ..
    '100% 33 laps') and 'FUEL RATIO:' (settings '0.01' .. '1.20') and no 'FUEL:' item: the
    tank is filled to the energy target x the ratio. A car without virtual energy has a
    'FUEL:' item instead. Any item may be missing; the menu is a list of items (the
    RepairAndRefuel screen nests the same list under pitMenu.pitMenu, which is taken too).
    """
    items = data
    for _ in range(2):
        if isinstance(items, dict):
            items = items.get("pitMenu")
    if not isinstance(items, list):
        return None
    out = {"fuel_item": False, "fuel_ratio": None, "fuel_ratio_max": None, "energy_target_pct": None}
    named = False
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        named = True
        name = item["name"].strip().upper()
        if name == "FUEL:":
            out["fuel_item"] = True
        elif name == "FUEL RATIO:":
            out["fuel_ratio"] = _ratio(_setting_text(item))
            settings = item.get("settings")
            if isinstance(settings, list) and settings and isinstance(settings[-1], dict):
                out["fuel_ratio_max"] = _ratio(settings[-1].get("text") if isinstance(settings[-1].get("text"), str)
                                               else None)
        elif name == "VIRTUAL ENERGY:":
            m = re.match(r"\s*(\d{1,3})\s*%", _setting_text(item) or "")
            if m and int(m.group(1)) <= 100:
                out["energy_target_pct"] = int(m.group(1))
    return out if named else None


# One setting of the pit menu's FUEL item: "45L/4 laps", "62.0gal/6 laps", "+30L/3 laps", "+ 1.6/2",
# "+0.0L", "62/6 laps". The forms are the ones CrewChief V4's pit-menu parser reads (MIT licence; see
# docs/LE-MANS-ULTIMATE.md); this is the app's own reading of them.
_MENU_FUEL = re.compile(r"\s*(\+)?\s*(\d+(?:\.\d+)?)\s*(gal|l)?\s*(?:/\s*(\d+)\s*(?:laps?)?)?\s*$", re.IGNORECASE)


def parse_menu_fuel(text) -> dict | None:
    """One setting of the pit menu's FUEL item -> {"l": the litres it says, "shown": the figure as
    the menu shows it (litres, or gallons in tenths), "unit": "L" or "gal", "laps": the laps the
    menu puts beside it (None when it gives none), "add": True for a "+" setting (litres to ADD, the
    game's relative fuel strategy), False for a fill-to level (the tank after the stop)}. None for a
    text that is not a fuel amount. With no unit, a figure in tenths is gallons and a whole figure
    litres, as CrewChief V4 reads rFactor 2's menu; Le Mans Ultimate writes "L" (CrewChief's own
    capture of a car without virtual energy: "5L/0 laps" to "63L/6 laps")."""
    m = _MENU_FUEL.match(text) if isinstance(text, str) else None
    if not m:
        return None
    shown = float(m.group(2))
    unit = (m.group(3) or "").lower()
    gal = unit == "gal" or (not unit and "." in m.group(2))
    litres = shown * GALLON_L if gal else shown
    if not 0.0 <= litres <= 500.0:
        return None
    return {"l": round(litres, 1), "shown": shown, "unit": "gal" if gal else "L",
            "laps": int(m.group(4)) if m.group(4) is not None else None, "add": m.group(1) is not None}


def parse_pit_fuel(data) -> dict | None:
    """/rest/garage/PitMenu/receivePitMenu -> the FUEL item of a car without virtual energy, as set
    now: {"set_l": the litres of the setting chosen (None when its text is not a fuel amount),
    "text": that setting's text as the menu shows it, "shown", "unit", "laps", "add" (parse_menu_fuel),
    "top_l": the most litres the menu offers, "steps": every setting the menu offers, in its order,
    as [litres, shown, laps]}. None with no FUEL item. The value is read from the chosen setting's
    text, never worked out from the index. Read only: the app never sets the menu. NOT YET SEEN
    LIVE: the item in a car of ours without virtual energy (the forms are CrewChief's)."""
    for item in _menu_items(data) or []:
        if not (isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip().upper() == "FUEL:"):
            continue
        text = _setting_text(item)
        now = parse_menu_fuel(text)
        settings = item.get("settings")
        steps = []
        for s in settings if isinstance(settings, list) else []:
            got = parse_menu_fuel(s.get("text")) if isinstance(s, dict) else None
            if got is not None and (now is None or (got["add"], got["unit"]) == (now["add"], now["unit"])):
                steps.append([got["l"], got["shown"], got["laps"]])
        out = {"set_l": None, "text": text.strip() if isinstance(text, str) else None, "shown": None,
               "unit": None, "laps": None, "add": None,
               "top_l": max(s[0] for s in steps) if steps else None, "steps": steps}
        if now is not None:
            out.update(set_l=now["l"], shown=now["shown"], unit=now["unit"], laps=now["laps"], add=now["add"])
        return out
    return None


def parse_pit_drivers(data) -> dict | None:
    """/rest/garage/PitMenu/receivePitMenu -> the team, from the 'DRIVER:' item: its settings are
    the team's drivers (one for a solo car), and the one set is who drives after the stop. None
    when the menu has no such item. Not yet seen in a team race: read, never changed."""
    items = data
    for _ in range(2):
        if isinstance(items, dict):
            items = items.get("pitMenu")
    if not isinstance(items, list):
        return None
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip().upper() == "DRIVER:":
            settings = item.get("settings")
            names = [s["text"].strip() for s in settings if isinstance(s, dict) and isinstance(s.get("text"), str)
                     and s["text"].strip()] if isinstance(settings, list) else []
            if not names:
                return None
            chosen = _setting_text(item)
            return {"drivers": names, "next": chosen.strip() if chosen and chosen.strip() else None}
    return None


def parse_pit_repair(data) -> bool | None:
    """/rest/garage/PitMenu/receivePitMenu -> whether the next stop repairs the damage, from the
    'DAMAGE:' item (settings 'Do Not Repair', 'Repair Body' on the GT3 as captured on 11 December
    2026): False when the setting says not to, True when it says repair, None when there is no such
    item or its setting says neither. Read only: the app never sets the menu."""
    for item in _menu_items(data) or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip().upper() == "DAMAGE:":
            low = (_setting_text(item) or "").lower()
            if re.search(r"\bnot\b", low):
                return False
            return True if "repair" in low else None
    return None


def _menu_items(data) -> list | None:
    items = data
    for _ in range(2):
        if isinstance(items, dict):
            items = items.get("pitMenu")
    return items if isinstance(items, list) else None


def _tyre_setting(item: dict) -> tuple[str | None, bool, bool] | None:
    """One TIRES item's current setting: (compound, mixed, changes). The setting's `type` is the
    clean compound name; its `text` ("New Wet ") ends in a space. "No Change" fits nothing; the
    game's "INVALID" and "Mixed Tyres" settings are a mixed set (per wheel)."""
    settings, i = item.get("settings"), item.get("currentSetting")
    if not isinstance(settings, list) or not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(settings):
        return None
    s = settings[i] if isinstance(settings[i], dict) else {}
    text = s.get("text").strip() if isinstance(s.get("text"), str) else ""
    kind = s.get("type").strip() if isinstance(s.get("type"), str) else ""
    low = text.lower()
    if low == "no change":
        return None, False, False
    if low == "invalid" or "mixed" in low:
        return None, True, True
    if kind:
        return kind, False, True
    if low.startswith("new "):
        return text[4:].strip() or None, False, True
    return None, False, False


def parse_pit_tyres(data) -> dict | None:
    """/rest/garage/PitMenu/receivePitMenu -> the tyres set for the next stop, from the 'TIRES:' item
    (settings 'No Change', 'New Medium ', 'New Wet ' ...; each new set has a `type`): {"tyres": the
    compound, None for No Change, "options": the compounds on offer, "mixed": a different compound
    per wheel}. Without a TIRES item, the four per-wheel items ('FL TIRE:' ...) decide. None when
    the menu has no tyre items. Read only: the app never sets the menu."""
    items = _menu_items(data)
    if items is None:
        return None
    whole, wheels, options = None, [], []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        name = item["name"].strip().upper()
        if name not in ("TIRES:", "FL TIRE:", "FR TIRE:", "RL TIRE:", "RR TIRE:"):
            continue
        for s in item.get("settings") if isinstance(item.get("settings"), list) else []:
            if isinstance(s, dict) and isinstance(s.get("text"), str) and s["text"].strip().lower().startswith("new ") \
                    and isinstance(s.get("type"), str) and s["type"].strip() and s["type"].strip() not in options:
                options.append(s["type"].strip())
        got = _tyre_setting(item)
        if got is None:
            continue
        if name == "TIRES:":
            whole = got
        else:
            wheels.append(got)
    if whole is None and not wheels:
        return None
    if whole is not None and not whole[1]:
        tyres, mixed = whole[0], False
    elif wheels:
        kinds = {w[0] for w in wheels}
        mixed = len(kinds) > 1 or any(w[1] for w in wheels)
        tyres = None if mixed else kinds.pop()
    else:
        tyres, mixed = None, True
    return {"tyres": tyres, "options": options, "mixed": mixed}


def parse_tyre_compounds(data) -> dict | None:
    """/rest/garage/UIScreen/TireManagement -> the compounds this car has, from
    optimalCompoundConditions.compounds[].type (["Medium", "Wet"] for a GT3), and the ones the
    garage offers new tyres of (tireInvGarageOptions.tireOptions: for each wheel, one entry per
    choice, its compoundIndex pointing into that list). As captured on 11 December 2026 the game
    counts new tyres only in all (tireInventory.newTires), not per compound, so no per-compound
    count is made up here."""
    try:
        compounds = data["optimalCompoundConditions"]["compounds"]
    except (KeyError, TypeError):
        return None
    names = [c["type"].strip() for c in compounds if isinstance(c, dict) and isinstance(c.get("type"), str)
             and c["type"].strip()] if isinstance(compounds, list) else []
    if not names:
        return None
    offered = None
    try:
        wheels = data["tireInvGarageOptions"]["tireOptions"]
    except (KeyError, TypeError):
        wheels = None
    if isinstance(wheels, list) and len(wheels) == 4 and all(isinstance(w, list) for w in wheels):
        per_wheel = []
        for w in wheels:
            per_wheel.append({names[o["compoundIndex"]] for o in w if isinstance(o, dict) and o.get("isUsed") is False
                              and isinstance(o.get("compoundIndex"), int) and 0 <= o["compoundIndex"] < len(names)})
        offered = [n for n in names if all(n in s for s in per_wheel)]
    return {"available": names, "new_offered": offered}


def parse_menu_swap(data) -> dict | None:
    """/rest/strategy/pitstop-estimate -> the driver swap time, when the pit menu has a swap set
    (`driverSwap` is 0 with no swap: then there is nothing to learn and None is returned). From
    the other parts of the estimate, whether the swap adds to the stop or runs alongside the fuel
    and energy: True (alongside), False (on top) or None (cannot tell)."""
    if not isinstance(data, dict):
        return None
    swap = data.get("driverSwap")
    if isinstance(swap, bool) or not isinstance(swap, (int, float)) or not 0 < swap < 600:
        return None
    parts = [data.get(k) for k in ("total", "fuel", "ve", "tires")]
    along = None
    if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in parts):
        total, fuel, ve, tires = (float(x) for x in parts)
        side = max(fuel, ve)
        alongside, on_top = abs(total - (max(side, swap) + tires)) <= 0.3, abs(total - (side + swap + tires)) <= 0.3
        along = True if alongside and not on_top else False if on_top and not alongside else None
    return {"driver_swap_s": float(swap), "swap_alongside": along}


# The session's rules (/rest/sessions): the idea is CrewChief's (its LMU_REST_API.cs reads
# SESSSET_Fuel_Usage once a session and its Fuel.cs keeps each lap's fuel at 1x). Each SESSSET_ item
# has a "currentValue" and a "stringValue"; CrewChief casts currentValue to a whole number for the
# fuel multiplier, but the items also carry "numStepsTotal" (a list of steps), so currentValue may
# be a step's index, not the multiplier. Only the words the game shows (stringValue, "2x") are read
# here, and only a value that reads plainly is used: anything else is None, for the driver to set.
# NOT YET SEEN LIVE: the answer itself, and whether an online server's settings show in it.
SESSION_PATH = "/rest/sessions/?"
SESSION_KEYS = {"fuel_x": "sessset_fuel_usage", "wear_x": "sessset_tire_wear",
                "formation_laps": "sessset_formation", "finish": "sessset_finish_criteria",
                "laps": "sessset_race_laps", "minutes": "sessset_race_time",
                "limited_tyres": "sessset_limited_tire_rules", "tyre_warmers": "sessset_tire_warmers"}
SESSION_MULT_MAX = 10.0      # a multiplier above this is not one (raceplan.MULT_RANGE)
SESSION_SAID_MAX = 40        # a setting's words longer than this are not kept
_TIMES = re.compile(r"^\s*(?:[x\u00d7]\s*(\d{1,2}(?:[.,]\d{1,3})?)|(\d{1,2}(?:[.,]\d{1,3})?)\s*[x\u00d7])\s*$", re.I)
_LAPS = re.compile(r"^\s*(\d{1,4})\s*laps?\s*$", re.I)
_MINUTES = re.compile(r"^\s*(\d{1,4}(?:[.,]\d{1,2})?)\s*(?:m|min|mins|minutes?)\s*$", re.I)
_HOURS = re.compile(r"^\s*(\d{1,3})\s*(?:h|hr|hrs|hours?)\s*(?:(\d{1,2})\s*(?:m|min|mins|minutes?))?\s*$", re.I)
_FORMATION = re.compile(r"^\s*(\d)\s*(?:formation\s+)?laps?\b", re.I)
_ON = ("on", "yes", "enabled", "true")
_OFF = ("off", "no", "disabled", "false", "none")


def _said(item) -> str | None:
    """A SESSSET_ item's stringValue, stripped: printable, SESSION_SAID_MAX long at most; else None."""
    text = item.get("stringValue") if isinstance(item, dict) else None
    if not isinstance(text, str):
        return None
    text = " ".join(text.split())
    return text if text and len(text) <= SESSION_SAID_MAX and text.isprintable() else None


def _times(text: str | None) -> float | None:
    """"2x", "x2", "1.5x" as the multiplier; None for anything else ("Normal", "Off", "0x", "2")."""
    m = _TIMES.match(text) if text else None
    if not m:
        return None
    x = float((m.group(1) or m.group(2)).replace(",", "."))
    return x if 0.1 <= x <= SESSION_MULT_MAX else None


def _length(finish: str | None, laps: str | None, minutes: str | None) -> dict:
    """The race length the settings give in so many words: {"laps": n} for a race to laps, {"minutes":
    m} for one to time; {} when the finish rule is not plainly one of them, or its figure does not
    read ("Laps & Time": the one that comes first is not known)."""
    f = (finish or "").lower()
    if "lap" in f and "time" not in f:
        m = _LAPS.match(laps or "")
        n = int(m.group(1)) if m else 0
        return {"laps": n} if 1 <= n <= 5000 else {}
    if "time" in f and "lap" not in f:
        m, h = _MINUTES.match(minutes or ""), _HOURS.match(minutes or "")
        x = float(m.group(1).replace(",", ".")) if m else \
            int(h.group(1)) * 60.0 + int(h.group(2) or 0) if h else 0.0
        return {"minutes": x} if 1 <= x <= 6000 else {}
    return {}


def _formation(text: str | None) -> int | None:
    """The formation laps the setting says: "1 lap", "2 formation laps", "Formation lap" (one),
    "No formation" (none); None for words that do not say a number of laps ("Rolling start")."""
    if not text:
        return None
    m = _FORMATION.match(text)
    if m:
        n = int(m.group(1))
        return n if 0 <= n <= 5 else None
    low = text.lower()
    if re.search(r"\bno formation\b", low):
        return 0
    if re.search(r"\bformation lap\b", low) and not re.search(r"\d", low):
        return 1
    return None


def _on_off(text: str | None) -> bool | None:
    low = (text or "").strip().lower()
    return True if low in _ON else False if low in _OFF else None


def parse_session_rules(data) -> dict | None:
    """/rest/sessions -> the session's rules as the game's settings give them, each None unless its
    words read plainly: {"fuel_x", "wear_x": the fuel use and tyre wear multipliers ("2x" is 2.0),
    "formation_laps", "finish": "laps", "time", "both" or None, "laps" or "minutes": the race length
    when the finish rule is plainly one of them, "limited_tyres", "tyre_warmers": True, False or None,
    "said": {each of those: the game's own words, or None}}. The keys are matched whatever their case
    (CrewChief's classes spell them both ways). None when the answer has no such setting at all."""
    if not isinstance(data, dict):
        return None
    items = {k.lower(): v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)}
    said = {key: _said(items.get(name)) for key, name in SESSION_KEYS.items()}
    if not any(name in items for name in SESSION_KEYS.values()):
        return None
    finish = (said["finish"] or "").lower()
    out = {"fuel_x": _times(said["fuel_x"]), "wear_x": _times(said["wear_x"]),
           "formation_laps": _formation(said["formation_laps"]),
           "finish": ("both" if "lap" in finish and "time" in finish else "laps" if "lap" in finish
                      else "time" if "time" in finish else None),
           "laps": None, "minutes": None,
           "limited_tyres": _on_off(said["limited_tyres"]), "tyre_warmers": _on_off(said["tyre_warmers"]),
           "said": said}
    out.update(_length(said["finish"], said["laps"], said["minutes"]))
    return out


def live_session_rules(*, port: int = WEB_API_PORT, map_name: str = MAP_NAME, timeout: float = 2.5) -> dict | None:
    """For the Race Day Brief in the start window (no engine running): the session the game has
    loaded and its rules, {"track": the game's track name, "cls": the player's class, "race": the
    session is a race, "rules": parse_session_rules(), "forecast": parse_forecast() or None}, or None.
    Shared memory is looked at first (read only): with no game, nothing else is done, so the brief
    works as it does without one. Then one GET of /rest/sessions on the game's web API (the timeout
    the background reads have), and one of the forecast (read_forecast: none when it does not answer,
    the rules kept). Never raises."""
    try:
        _generic, scoring, _telem, _size, _slots = read_raw(map_name)
        info = scoring.scoringInfo
        track = _text(info.mTrackName)
        count = info.mNumVehicles
        me = next((scoring.vehScoringInfo[i] for i in range(count) if scoring.vehScoringInfo[i].mIsPlayer), None) \
            if 0 < count <= MAX_VEHICLES else None
        if not track or me is None:
            return None
        cls = class_name(_text(me.mVehicleClass))
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{SESSION_PATH}", timeout=timeout) as resp:
            rules = parse_session_rules(json.loads(resp.read().decode("utf-8-sig", "replace")))
    except Exception:                            # noqa: BLE001 - no game, no answer, a changed API: no rules
        return None
    if rules is None:
        return None
    return {"track": track, "cls": cls, "race": info.mSession >= 10, "rules": rules,
            "forecast": read_forecast(port=port, timeout=timeout)}


# The weather forecast (/rest/sessions/weather): for each session ("PRACTICE", "QUALIFY", "RACE"), five
# points named for where they fall in it (weather.FORECAST_NODES: START, NODE_25, NODE_50, NODE_75,
# FINISH), each with WNV_RAIN_CHANCE (percent), WNV_SKY (a number for the kind of sky) and
# WNV_TEMPERATURE, each an item with a "currentValue" as the SESSSET_ items have. NOT YET SEEN LIVE:
# the answer itself (the layout is from other tools' reading of the game, not checked on a running
# game), the sky's numbers and the temperature's unit (taken as Celsius). Anything that does not read
# plainly is left out; an answer with no chance of rain anywhere is no forecast.
FORECAST_PATH = "/rest/sessions/weather"
FORECAST_TEMP_RANGE = (-40.0, 70.0)          # a temperature outside this is not one in Celsius
_PCT = re.compile(r"^\s*(\d{1,3}(?:[.,]\d+)?)\s*%?\s*$")


def _wnv(node: dict, name: str) -> float | None:
    """One WNV_ item of a forecast point: its currentValue as a number (a bare number too), else the
    number in its stringValue ("40%"); None when neither reads."""
    item = node.get(name.lower())
    if isinstance(item, dict):
        lowered = {k.lower(): v for k, v in item.items() if isinstance(k, str)}
        v = finite(lowered.get("currentvalue"))
        if v is not None:
            return v
        text = lowered.get("stringvalue")
        m = _PCT.match(text) if isinstance(text, str) else None
        return float(m.group(1).replace(",", ".")) if m else None
    return finite(item)


def parse_forecast(data) -> dict | None:
    """/rest/sessions/weather -> the forecast of each session the answer has, {"practice", "qualify",
    "race": [{"at": 0 to 1 of the session, "node": the game's name for the point, "rain_pct": 0 to 100,
    "sky": the game's number or None, "temp_c": or None}]}, only the points with a chance of rain that
    reads, in order. The keys are matched whatever their case. None when no session has one. Never
    raises."""
    try:
        if not isinstance(data, dict):
            return None
        top = {k.lower(): v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)}
        out = {}
        for key, name in FORECAST_SESSIONS:
            ses = top.get(name.lower())
            if not isinstance(ses, dict):
                continue
            ses = {k.lower(): v for k, v in ses.items() if isinstance(k, str) and isinstance(v, dict)}
            points = []
            for node, at in FORECAST_NODES:
                got = ses.get(node.lower())
                if not isinstance(got, dict):
                    continue
                got = {k.lower(): v for k, v in got.items() if isinstance(k, str)}
                pct = _wnv(got, "WNV_RAIN_CHANCE")
                if pct is None or not 0.0 <= pct <= 100.0:
                    continue
                sky = _wnv(got, "WNV_SKY")
                temp = _wnv(got, "WNV_TEMPERATURE")
                points.append({"at": at, "node": node, "rain_pct": round(pct, 1),
                               "sky": int(sky) if sky is not None and sky == int(sky) and 0 <= sky <= 50 else None,
                               "temp_c": round(temp, 1) if temp is not None
                               and FORECAST_TEMP_RANGE[0] <= temp <= FORECAST_TEMP_RANGE[1] else None})
            if points:
                out[key] = points
        return out or None
    except Exception:                            # noqa: BLE001 - a changed answer: no forecast, never a stop
        return None


def read_forecast(*, port: int = WEB_API_PORT, timeout: float = 2.5) -> dict | None:
    """One GET of the forecast (parse_forecast), for the Race Day Brief with no engine running. None
    with no game, no answer or nothing that reads. Never raises."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{FORECAST_PATH}", timeout=timeout) as resp:
            return parse_forecast(json.loads(resp.read().decode("utf-8-sig", "replace")))
    except Exception:                            # noqa: BLE001 - no game, no answer, a changed API: none
        return None


class _WebApi(threading.Thread):
    """Reads the game's web API in the background so a slow answer never holds up the screen.

    GET requests only: it never changes anything in the game.
    """
    FETCHES = (   # key, path, parser, every n-th cycle, seconds a value is kept (None = for the session)
        ("menu_stop_s", "/rest/strategy/pitstop-estimate", parse_menu_stop, 1, 20.0),
        # The driver swap time, from the same answer (one GET serves both): kept for the session,
        # since the estimate only shows it while a swap is set in the menu.
        ("menu_swap", "/rest/strategy/pitstop-estimate", parse_menu_swap, 1, None),
        # What the damage repair adds to the stop, from the same answer (extra "pit_repair_s").
        ("menu_repair_s", "/rest/strategy/pitstop-estimate", parse_menu_repair, 1, 20.0),
        # What the pit menu is set to (the driver changes it): read every cycle, GET only.
        # Kept a minute, so one slow answer does not switch the fuel-ratio plans off and on.
        ("pit_menu", "/rest/garage/PitMenu/receivePitMenu", parse_pit_menu, 1, 60.0),
        ("pit_drivers", "/rest/garage/PitMenu/receivePitMenu", parse_pit_drivers, 1, 60.0),   # the team
        ("pit_tyres", "/rest/garage/PitMenu/receivePitMenu", parse_pit_tyres, 1, 60.0),       # tyres for the stop
        ("pit_repair", "/rest/garage/PitMenu/receivePitMenu", parse_pit_repair, 1, 60.0),     # repair or not
        # The FUEL item of a car without virtual energy: the litres set (parse_pit_fuel).
        ("pit_fuel", "/rest/garage/PitMenu/receivePitMenu", parse_pit_fuel, 1, 60.0),
        # The seconds the menu's DAMAGE setting says ("Repair Body (30s)"), and the estimate's parts
        # (the stop time stood still: stoptime.game_stop). Read every cycle; in the pit lane the
        # pit menu and the estimate (only those: FAST_PATHS) are read once a second too.
        ("menu_repair_text", "/rest/garage/PitMenu/receivePitMenu", parse_menu_repair_text, 1, 60.0),
        ("menu_estimate", "/rest/strategy/pitstop-estimate", parse_pit_estimate, 1, 20.0),
        ("numbers", "/rest/watch/standings", parse_standings, 6, None),
        ("standings_fields", "/rest/watch/standings", parse_standings_fields, 6, None),
        # The two garage screens are asked for rarely: they are the game's own menu pages,
        # they are large, and what is wanted from them only changes at a pit stop.
        ("new_tyres", "/rest/garage/UIScreen/TireManagement", parse_new_tyres, 6, 120.0),
        ("compounds", "/rest/garage/UIScreen/TireManagement", parse_tyre_compounds, 6, 120.0),
        ("pit_times", "/rest/garage/UIScreen/RepairAndRefuel", parse_pit_times, 0, None),   # 0 = until it answers
        # The car's condition from the same screen (parse_wearables): every other cycle (10 s; the
        # screen is large), kept 30 s. Gone from the answer: gone from the snapshot within 30 s.
        ("condition", "/rest/garage/UIScreen/RepairAndRefuel", parse_wearables, 2, 30.0),
        # The session's rules (the fuel and tyre wear multipliers, the formation laps, the length):
        # once a session, until it answers (clear() at a new session asks again).
        ("session_rules", SESSION_PATH, parse_session_rules, 0, None),
        # The weather forecast (parse_forecast): about once a minute (every 12th cycle of 5 s, and at
        # once in a new session), kept three minutes, so one slow answer does not drop it and one the
        # game stops giving is gone soon after.
        ("forecast", FORECAST_PATH, parse_forecast, 12, 180.0),
    )
    CYCLE_S = 5.0
    PIT_CYCLE_S = 1.0      # while the player is in the pit lane: a repair chosen in the box shows at once
    # Read every PIT_CYCLE_S in the pit lane: the small answers the stop time comes from. Everything
    # else keeps its own pace in CYCLE_S cycles of the clock (the garage screens are large).
    FAST_PATHS = ("/rest/garage/PitMenu/receivePitMenu", "/rest/strategy/pitstop-estimate")

    def __init__(self, port: int, host: str = "127.0.0.1"):
        super().__init__(daemon=True, name="lmu-web-api")
        self.base = f"http://{host}:{port}"
        self._lock = threading.Lock()
        self._data: dict[str, tuple[float | None, object]] = {}   # key -> (time it expires, value)
        self._read_at: dict[str, float] = {}     # key -> when the value kept was read (time.monotonic())
        self._wake = threading.Event()
        self._closed = False
        self._cycle = 0
        self._fast = False                 # the player is in the pit lane: PIT_CYCLE_S
        self._full_at: float | None = None # when the last full cycle ran (time.monotonic())

    def set_fast(self, fast: bool) -> None:
        """The player went into the pit lane (True) or came out: read once a second while in it, and
        at once on the way in."""
        if fast and not self._fast:
            self._wake.set()
        self._fast = bool(fast)

    def values(self) -> dict:
        now = time.monotonic()
        with self._lock:
            return {k: v for k, (until, v) in self._data.items() if until is None or now < until}

    def age(self, key: str) -> float | None:
        """Seconds since the value kept for `key` was read from the game (Claude is told how old the
        forecast is); None when there is none kept, or it has run out."""
        now = time.monotonic()
        with self._lock:
            got, at = self._data.get(key), self._read_at.get(key)
            if got is None or at is None or (got[0] is not None and now >= got[0]):
                return None
            return max(0.0, now - at)

    def clear(self) -> None:
        """Forget everything (new session) and fetch again straight away."""
        with self._lock:
            self._data.clear()
            self._read_at.clear()
        self._cycle = 0
        self._full_at = None
        self._wake.set()

    def close(self) -> None:
        self._closed = True
        self._wake.set()

    def due(self, now: float) -> tuple[bool, int]:
        """(a full cycle now, its number): a full cycle every CYCLE_S of the clock, whatever the wait
        between passes; between them (in the pit lane) only FAST_PATHS are read."""
        full = self._full_at is None or now - self._full_at >= self.CYCLE_S - 0.05
        if full:
            self._full_at = now
            cycle, self._cycle = self._cycle, self._cycle + 1
            return True, cycle
        return False, self._cycle

    def run(self) -> None:
        while not self._closed:
            full, cycle = self.due(time.monotonic())
            got: dict[str, object] = {}           # path -> its answer this cycle: one GET per path
            for key, path, parse, every, keep_s in self.FETCHES:
                if not full and (path not in self.FAST_PATHS or every != 1):
                    continue                      # a pit-lane pass: the stop's figures only
                with self._lock:
                    have = key in self._data
                if (cycle % every) if every else have:
                    continue
                try:
                    if path not in got:
                        got[path] = None
                        with urllib.request.urlopen(self.base + path, timeout=2.5) as resp:
                            # (utf-8-sig: an answer that starts with a byte order mark still reads)
                            got[path] = json.loads(resp.read().decode("utf-8-sig", "replace"))
                    if got[path] is None:
                        continue                  # (it failed a moment ago: not asked twice)
                    value = parse(got[path])
                except (OSError, ValueError):
                    continue                      # API not there, busy or changed: keep what we have
                if self._closed:
                    return
                if value is not None and value != {}:
                    with self._lock:
                        now = time.monotonic()
                        self._data[key] = (None if keep_s is None else now + keep_s, value)
                        self._read_at[key] = now
            self._wake.wait(self.PIT_CYCLE_S if self._fast else self.CYCLE_S)
            self._wake.clear()


class _Outline:
    """Builds the track map from cars' clean laps (_LapTrails): one point per stretch of lap distance.

    A saved map without the OUTLINE_V mark (drawn by an earlier version from every sample out of the
    pits, the pit exit and entry roads too) is shown meanwhile, and drawn again from clean laps: the
    new one takes its place, and its file, once it is complete.
    """

    def __init__(self, name: str, length_m: float, cache_dir: Path | None):
        self.name, self.length = name, length_m
        self.n = max(120, min(900, round(length_m / 12.0)))
        self.points: dict[int, tuple[float, float, float, bool]] = {}   # bucket -> x, y, frac, from player
        self.complete = False
        self.rev = 0
        self.sector_ends: list[float] | None = None
        self._redraw: dict[int, tuple[float, float, float, bool]] | None = None   # the new map, while the old shows
        self._file = cache_dir / f"{_slug(name)}.json" if cache_dir else None
        self._load()

    @property
    def redrawing(self) -> bool:
        return self._redraw is not None

    def _load(self) -> None:
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
            rows = data["outline"]
            if abs(data["length_m"] - self.length) > 0.01 * self.length or len(rows) < 50:
                return
            self.points = {i: (float(r[0]), float(r[1]), float(r[2]), True) for i, r in enumerate(rows)}
            ends = data.get("sector_ends")
            if ends and len(ends) == 2:
                self.sector_ends = [float(ends[0]), float(ends[1])]
            self.complete = True
            self.rev = 1
            if data.get("outline_v") != OUTLINE_V:
                self._redraw = {}
        except (AttributeError, OSError, ValueError, KeyError, TypeError, IndexError):
            pass                                  # no saved map for this track yet

    def add_lap(self, samples: list[tuple[float, float, float]], is_player: bool) -> None:
        """One car's whole clean lap of (lap fraction, x, y). The player's points take the place of other
        cars' (their line is the one the driver knows); otherwise the first point in each stretch stays."""
        if self.complete and self._redraw is None:
            return
        points = self.points if self._redraw is None else self._redraw
        grew = False
        for frac, x, y in samples:
            b = min(self.n - 1, int(frac * self.n))
            have = points.get(b)
            if have is None or (is_player and not have[3]):
                points[b] = (x, y, frac, is_player)
                grew = True
        if len(points) >= 0.985 * self.n:
            if self._redraw is not None:
                self.points, self._redraw = self._redraw, None
            self.complete = True
            self.rev += 1
            self.save()
        elif grew and self._redraw is None:       # let the screen redraw as the new map grows
            self.rev += 1

    def rows(self) -> list[list[float]]:
        pts = sorted(self.points.values(), key=lambda p: p[2])
        return [[round(x, 1), round(y, 1), round(f, 4)] for x, y, f, _ in pts]

    def save(self) -> None:
        if not self._file or not self.complete:
            return
        # Merged into the file: the track's pit lane, measured from the player's stops, is kept in it
        # too (stoptime.py). An old map still being drawn again keeps no mark.
        from .stoptime import merge_write
        data = {"name": self.name, "length_m": round(self.length, 1),
                "sector_ends": self.sector_ends, "outline": self.rows()}
        if self._redraw is None:
            data["outline_v"] = OUTLINE_V
        merge_write(self._file, data)


class _LapTrail:
    """One car's lap in progress, for the map."""
    __slots__ = ("prev", "lap", "pit_at", "held")

    def __init__(self):
        self.prev: tuple[float, float, float] | None = None   # (lap fraction, x, y) at the last sample
        self.lap: list[tuple[float, float, float]] | None = None   # since the line; None: not a clean lap
        self.pit_at: float | None = None          # session time last seen in the pits (or stopped)
        self.held: list[tuple[float, list, bool]] = []   # (drawn from this time, lap, from the player)


class _LapTrails:
    """Hands every car's whole clean laps to the map, and nothing else.

    A lap is clean when the car crossed the line at both ends of it with every sample seen in between:
    never in the pit lane or the garage, never stopped, never a jump (going back, a gap, a reset to
    somewhere else). The lap after the car left the pits counts only if it began MAP_PIT_MARGIN_S
    after the car was last in them, and a finished lap waits that long before it is drawn, and is
    dropped if the car goes into the pits meanwhile: so the pit exit and entry roads, which the game
    counts as out of the pits, are never drawn even where they cross the line.
    """

    def __init__(self, length_m: float):
        self.length = length_m
        self._cars: dict[int, _LapTrail] = {}

    def forget(self) -> None:
        """Every lap in progress and every finished lap still waiting is dropped (the driver at the
        monitor: nothing seen then is drawn, and a lap begun before it is not seen whole)."""
        self._cars.clear()

    def feed(self, car: int, et: float, frac: float | None, x: float, y: float, speed_kph: float,
             in_pit: bool, is_player: bool) -> list[tuple[list, bool]]:
        """One sample of one car (frac None: its lap distance is not known). Returns the laps to draw now,
        as (samples, from the player)."""
        t = self._cars.setdefault(car, _LapTrail())
        ready = [(lap, mine) for at, lap, mine in t.held if et >= at]
        t.held = [h for h in t.held if et < h[0]]
        if in_pit or speed_kph < MAP_STOPPED_KPH:
            t.pit_at, t.held, t.lap = et, [], None   # the lap that ended just now ran into the pits: not drawn
        if frac is None or not (math.isfinite(x) and math.isfinite(y)):
            t.prev = t.lap = None
            return ready
        prev, t.prev = t.prev, (frac, x, y)
        if prev is None:
            return ready
        pf, px, py = prev
        crossed = pf - frac > 0.5
        step = frac - pf + (1.0 if crossed else 0.0)
        if step < -0.002 or step > 0.05 or math.hypot(x - px, y - py) > 1.5 * max(0.0, step) * self.length + 30.0:
            t.lap = None                          # a jump: not one lap seen whole
            return ready
        if crossed:
            if t.lap is not None:
                t.held.append((et + MAP_PIT_MARGIN_S, t.lap, is_player))
            near_pits = in_pit or (t.pit_at is not None and et - t.pit_at < MAP_PIT_MARGIN_S)
            t.lap = None if near_pits else []
        if t.lap is not None and speed_kph > MAP_MIN_KPH:
            t.lap.append((frac, x, y))
        return ready


# -- the lap after the clock (practice, qualifying, warm-up) ------------------

CLOCK_LAP_MAX_S = 600.0      # the lap after the clock: over this long after the clock ran out, the session is over anyway


class ClockLap:
    """The player's lap in progress when the clock runs out outside a race.

    In practice, qualifying and warm-up Le Mans Ultimate goes straight to game phase 8 (session over)
    as the clock runs out, while the lap the player is on still counts once it is finished. So the
    session is over for this car (Snapshot.finished) only once that lap has been finished at the line,
    or the car is back in the pits or the garage (or the driver at the monitor, or the game puts the
    car out), and until then the lap time, sector and best lap calls go on as on any lap. The update
    that crosses the line is not over yet, so the lap is logged, called and counted as any other (the
    practice data run's last lap with it); from the next one the session is over. A car already in the
    pits or the garage as the clock runs out (or already finished: the game's mFinishStatus) is over
    at once. CLOCK_LAP_MAX_S after the clock ran out the session is over in any case (a car stopped on
    the track). Races are not this: there the leader's flag ends it, as ever. NOT YET SEEN LIVE: the
    game counting that lap (mTotalLaps up, mFinishStatus 1 at the line).

    update() gives (over, state): state None outside it, "lap" while the lap is driven, "done" from
    the update that crossed the line on (extra["clock_lap"], ["clock_lap_done"])."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._laps: int | None = None           # the laps done when the clock ran out (None: not run out)
        self._at: float | None = None            # session time it ran out
        self._crossed = False                    # the lap was finished at the line, on an earlier update
        self._over = False
        self._prev: int | None = None            # the laps done on the update before

    def update(self, *, ended: bool, laps: int, finish_status: int, in_pit: bool, live: bool,
               et: float) -> tuple[bool, str | None]:
        """`ended`: the game says the session is over (phase 8) or the player finished (mFinishStatus
        1); `laps` the player's laps done, `in_pit` in the pit lane or the garage, `live` the driver in
        the car (mInRealtime), `et` the session time."""
        prev, self._prev = self._prev, laps
        if self._over:
            return True, "done" if self._crossed else None
        if not ended:
            return False, None
        if self._laps is None:
            # The clock has just run out (or the app has just come in). Crossing the line on this very
            # update with the game already saying finished: that crossing is the lap's end.
            self._at = et
            if finish_status == 1 and prev is not None and laps > prev and not in_pit:
                self._laps, self._crossed = prev, True
                return False, "done"
            if finish_status != 0 or in_pit or not live:
                self._over = True
                return True, None
            self._laps = laps
        if self._crossed:
            self._over = True                    # the update after the line
            return True, "done"
        if laps > self._laps or finish_status == 1:
            self._crossed = True                 # over the line: this update still counts the lap
            return False, "done"
        if finish_status != 0 or in_pit or not live or et - self._at > CLOCK_LAP_MAX_S:
            self._over = True
            return True, None
        return False, "lap"


# -- the source ---------------------------------------------------------------

class LmuSource:
    """Live Le Mans Ultimate data in the shape the rest of the app expects."""

    def __init__(self, cache_dir: str | Path | None = "tracks", map_name: str = MAP_NAME,
                 web_api_port: int | None = WEB_API_PORT):
        self.map_name = map_name
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self._api_port = web_api_port            # None = do not use the game's web API
        self._api: _WebApi | None = None
        self.session_id: tuple | None = None     # changes when the track, session or car changes
        self.outline_rev = 0                     # changes when the recorded outline has grown
        self._restarts = 0
        self._outline: _Outline | None = None
        self._trails: _LapTrails | None = None   # each car's lap in progress for the map, per session
        self._counted = CountedLaps()           # each car's laps the game counts (mCountLapFlag), per session
        self._clock_lap = ClockLap()             # outside a race, the lap after the clock (per session)
        self._reset()

    def _reset(self) -> None:
        self._last_et = -1.0
        self._started: set[int] = set()          # cars that have crossed the line once
        self._sector: dict[int, int] = {}
        self._sector_seen: list[float | None] = [None, None]
        self._energy_seen = False
        self._telemetry: dict | None = None      # last good values for the player's car
        self._penalty: tuple | None = None       # (kind, reason, stop-and-go seconds) of the player's last one
        self._green_at: float | None = None
        self._counted.reset()
        self._clock_lap.reset()
        if self._api:
            self._api.clear()

    # -- interface ----------------------------------------------------------
    def poll(self) -> Snapshot:
        generic, scoring, telem, _size, compounds = read_raw(self.map_name)
        if self._api is None and self._api_port:  # the game is there: start asking its web API too
            self._api = _WebApi(self._api_port)
            self._api.start()
        return self._snapshot(scoring, telem, compounds)

    def close(self) -> None:
        if self._api:
            self._api.close()

    def track_outline(self) -> list[list[float]]:
        """[x, y, lap_frac] rows, as far as the lap has been recorded so far."""
        return self._outline.rows() if self._outline else []

    def track_extra(self) -> dict:
        o = self._outline
        return {"complete": bool(o and o.complete), "sector_ends": o.sector_ends if o else None}

    # -- translation --------------------------------------------------------
    def _snapshot(self, scoring: _ScoringData, telem: _Telem | None,
                  compounds: dict[int, dict] | None = None) -> Snapshot:
        # Each car's telemetry slot in short (_slots); a plain name is taken as the compound alone.
        slots = {k: (v if isinstance(v, dict) else {"compound": v}) for k, v in (compounds or {}).items()}
        info = scoring.scoringInfo
        track = _text(info.mTrackName)
        length = info.mLapDist
        count = info.mNumVehicles
        if not (0 < count <= MAX_VEHICLES) or not track or not math.isfinite(length) or length <= 0:
            raise SourceNotReady(NO_SESSION)
        vehicles = [scoring.vehScoringInfo[i] for i in range(count)]
        me = live_player(vehicles)               # SourceNotReady(REPLAY) while a replay plays

        et = info.mCurrentET
        key = (track, info.mSession, round(length), _text(me.mVehicleName))
        restarted = et < self._last_et - 5.0
        if self.session_id is None or self.session_id[0] != key or restarted:
            self._restarts += 1
            self.session_id = (key, self._restarts)
            self._reset()
            self._trails = _LapTrails(length)
            if self._outline is None or (self._outline.name, round(self._outline.length)) != (track, round(length)):
                self._outline = _Outline(track, length, self.cache_dir)
            if self._outline.sector_ends:         # keep refining what an earlier session found
                self._sector_seen = list(self._outline.sector_ends)
        self._last_et = et
        outline = self._outline

        is_race = info.mSession >= 10
        phase = info.mGamePhase
        if phase >= 5 and self._green_at is None:
            self._green_at = et
        # Before the start (and for a few seconds after it) cars stand on the grid: not incidents.
        settling = is_race and (self._green_at is None or et - self._green_at < 15.0)
        api = self._api.values() if self._api else {}
        numbers = api.get("numbers") or {}
        menu = api.get("pit_menu") or {}
        crew = api.get("pit_drivers") or {}
        swap = api.get("menu_swap") or {}
        tyres_menu = api.get("pit_tyres")
        kinds = api.get("compounds") or {}
        # The driver in the car (mInRealtime), not at the monitor or in the garage screen, and the car
        # in the player's own hands (mControl), not the AI's: extra["in_realtime"], ["player_control"].
        # At the monitor no car's samples go to the map (each lap in progress is dropped: it is not
        # seen whole); the AI driving the player's car: none of the player's. NOT YET SEEN LIVE.
        realtime = bool(info.mInRealtime)
        control = CONTROL_NAMES.get(int(me.mControl))
        if not realtime:
            self._trails.forget()

        cars: list[CarSnap] = []
        for v in vehicles:
            cls = class_name(_text(v.mVehicleClass))
            # A precaution only: Le Mans Ultimate has no safety car (and no full-course yellow), but
            # a pace or safety class would be no racing car.
            if "pace" in cls.lower() or "safety" in cls.lower():
                continue
            frac = min(0.9999, max(0.0, v.mLapDist / length)) if math.isfinite(v.mLapDist) else 0.0
            map_frac = frac if math.isfinite(v.mLapDist) else None   # as the game gives it, for the map
            in_pit = bool(v.mInPits or v.mInGarageStall)
            speed = math.sqrt(v.mLocalVel.x ** 2 + v.mLocalVel.y ** 2 + v.mLocalVel.z ** 2) * 3.6
            if not math.isfinite(speed):
                speed = 0.0
            laps = max(0, v.mTotalLaps)
            # On the grid the car sits just before the line with no laps done: that is the
            # start of lap 1, not 98% of the way round it.
            if v.mID not in self._started:
                if laps > 0 or frac < 0.5:
                    self._started.add(v.mID)
                else:
                    frac = 0.0
            x, y = v.mPos.x, v.mPos.z             # world y is height; the map is x against z
            last = _positive(v.mLastLapTime)
            s1, s2 = _positive(v.mLastSector1), _positive(v.mLastSector2)
            sectors = None
            if last and s1 and s2 and s2 > s1 and last > s2:
                sectors = (s1, s2 - s1, last - s2)
            # The lap in progress: mCurSector1 once sector 1 is done, mCurSector2 (sectors 1 + 2)
            # once sector 2 is; the SDK says "if valid", and -1 or 0 until then.
            # Not yet seen live when the game clears them for a new lap: one equal to the last
            # lap's (the same double, which a new time practically never is) is the lap before's.
            c1, c2 = _positive(v.mCurSector1), _positive(v.mCurSector2)
            if c1 and c1 == v.mLastSector1:
                c1 = c2 = None
            if c2 and c2 == v.mLastSector2:
                c2 = None
            cur = None
            if c1:
                cur = (c1, c2 - c1) if c2 and c2 > c1 else (c1,)
            # When the lap in progress began. In a race the first lap begins at the green
            # flag, wherever on the grid the car is (so it was for all 30 cars in the race of
            # 11 December 2026, by the game's results file: tests/data/watkins_glen_race.json).
            lap_start = v.mLapStartET if math.isfinite(v.mLapStartET) and 0.0 <= v.mLapStartET <= et else None
            # Where the car is across the road, for the stopped or slow car call (hazards.py): mPathLateral
            # against mTrackEdge, positive to the right (hazards.track_place). NOT YET SEEN LIVE: the side.
            side, off_track = track_place(v.mPathLateral, v.mTrackEdge)
            # Whether the game counts the lap in progress and the lap before (mCountLapFlag: lapcount.py,
            # the idea CrewChief's), and the best lap with any the game did not count left out.
            # NOT YET SEEN LIVE: the flag on a cut lap.
            counts, last_counts, best = self._counted.feed(v.mID, laps, v.mCountLapFlag, in_pit, last,
                                                           _positive(v.mBestLapTime))
            cars.append(CarSnap(
                id=v.mID, number=car_number(_text(v.mVehicleName), numbers.get(v.mID) or v.mID),
                driver=_text(v.mDriverName),
                cls=cls, place=v.mPlace, laps=laps, lap_frac=frac, x=x, y=y, speed_kph=speed,
                out={2: "dnf", 3: "dq"}.get(int(v.mFinishStatus)),
                in_pit=in_pit, last_lap_s=last, best_lap_s=best, lap_counts=counts, last_lap_counts=last_counts,
                last_sectors=sectors, cur_sectors=cur, pit_stops=max(0, v.mNumPitstops), lap_start_s=lap_start,
                # The car's compound from its telemetry slot, when the game fills it (None: inferred).
                compound=(slots.get(v.mID) or {}).get("compound"),
                compound_from="game" if (slots.get(v.mID) or {}).get("compound") else None,
                pit_detail=self._pit_detail(v, slots.get(v.mID)),
                # The game's own timing gaps (game_gap), in a race only.
                behind_leader=game_gap(v.mLapsBehindLeader, v.mTimeBehindLeader, v.mPlace, True) if is_race else None,
                behind_next=game_gap(v.mLapsBehindNext, v.mTimeBehindNext, v.mPlace, False) if is_race else None,
                side=side, off_track=off_track))

            # The map: the car's whole clean laps only (_LapTrails), from the lap distance as the game
            # gives it (a car on the grid is then just before the line, and its start is a crossing).
            # Nothing more to draw once the map is done (and not being drawn again).
            if realtime and (not outline.complete or outline.redrawing):
                ai_mine = v.mID == me.mID and control == "ai"   # the AI's lap in the player's car: not drawn
                for lap, mine in self._trails.feed(v.mID, et, None if ai_mine else map_frac, x, y, speed, in_pit,
                                                   bool(v.mIsPlayer)):
                    outline.add_lap(lap, mine)
            on_track = v.mID in self._started and not in_pit
            if on_track and speed > MAP_MIN_KPH:
                self._learn_sectors(v.mID, v.mSector, frac)
            else:
                self._sector.pop(v.mID, None)
        self.outline_rev = outline.rev

        status = int(me.mFinishStatus)
        if is_race:
            finished, clock_lap = phase == 8 or status != 0, None
        else:
            # Practice, qualifying, warm-up: the lap the player is on as the clock runs out still
            # counts, so the session is over only once it is done (ClockLap).
            finished, clock_lap = self._clock_lap.update(
                ended=phase == 8 or status != 0, laps=max(0, me.mTotalLaps), finish_status=status,
                in_pit=bool(me.mInPits or me.mInGarageStall), live=realtime, et=et)
        # Phase 6: the game shows a yellow all round the track (the module notes). Not a full-course
        # yellow: nothing slows the field, so it is only lit sectors, like any local yellow.
        all_yellow = phase == 6
        local = [info.mSectorFlag[i] == SECTOR_FLAG_YELLOW for i in SECTOR_FLAG_INDEX]
        flag = "finish" if finished else "yellow" if all_yellow else "green"

        tele = self._player_values(telem)
        penalties = max(0, int(me.mNumPenalties))
        # For the traffic calls (traffic.py): the blue flag shown to the player (mFlag 6), and the game's
        # estimate of each class's lap (the median of its cars' mEstimatedLapTime).
        est: dict[str, list[float]] = {}
        for v in vehicles:
            if math.isfinite(v.mEstimatedLapTime) and v.mEstimatedLapTime > 0:
                est.setdefault(class_name(_text(v.mVehicleClass)), []).append(v.mEstimatedLapTime)
        class_est = {k: sorted(x)[len(x) // 2] for k, x in est.items()}
        stream = getattr(scoring, "stream_text", "")
        for got in parse_penalties(stream, me.mID):
            self._penalty = got
        if penalties == 0:
            self._penalty = None
        pen_kind, pen_reason, pen_stop = self._penalty or (None, None, None)
        lap_limit = info.mMaxLaps if is_race and 0 < info.mMaxLaps < 100000 else None
        clock = self._clock_left(info)
        tyre_extra = {"game": "lmu"}
        if kinds.get("available"):
            tyre_extra["compounds_available"] = list(kinds["available"])
        if kinds.get("new_offered") is not None:
            tyre_extra["compounds_new_offered"] = list(kinds["new_offered"])
        if tyres_menu is not None:               # absent until the pit menu has been read
            tyre_extra.update(pit_menu_tyres=tyres_menu["tyres"], pit_menu_tyre_options=tyres_menu["options"],
                              pit_menu_tyres_mixed=tyres_menu["mixed"])
        # The damage repair (hits.py, the Engineer's state["damage"]): the seconds the game's pit estimate
        # says it adds to the next stop whenever the estimate gave a figure, 0 included (0 = nothing to
        # repair, so a finished repair clears the old figure; an estimate with a total and no damage
        # part is 0 too: parse_menu_repair; absent = not known), and whether the pit menu's DAMAGE
        # item is set to repair (None until read, or with no such item).
        # NOT YET SEEN LIVE with damage on the car.
        repair_s = api.get("menu_repair_s")
        if repair_s is not None:
            tyre_extra["pit_repair_s"] = repair_s
        tyre_extra["repair_set"] = api.get("pit_repair")
        # The seconds in the DAMAGE setting's text ("Repair Body (30s)"; 0 for "Do Not Repair"), and the
        # pit estimate's parts, for the time stood still (stoptime.py): read once a second in the pits.
        text_s = (api.get("menu_repair_text") or {}).get("s")
        if text_s is not None:
            tyre_extra["pit_menu_repair_s"] = text_s
        if api.get("menu_estimate"):
            tyre_extra["pit_menu_estimate"] = dict(api["menu_estimate"])
        # The car's condition from the RepairAndRefuel screen (parse_wearables: the game's own figures,
        # scale not known), left out until it has been read or when the game gives none.
        cond = api.get("condition")
        if cond:
            tyre_extra["condition"] = {"aero": cond.get("aero"),
                                       **{k: None if cond.get(k) is None else list(cond[k]) for k in ("suspension", "brakes")}}
        if self._api is not None:
            self._api.set_fast(bool(me.mInPits))
        return Snapshot(
            elapsed_s=et, time_left_s=self._time_left(info, vehicles), flag=flag,
            yellow_sectors=[True, True, True] if all_yellow and not finished else local,
            cars=cars, player_id=me.mID, fuel_l=tele["fuel_l"], fuel_capacity_l=tele["capacity_l"],
            energy_pct=tele["energy_pct"], track_name=track, track_length_m=length, finished=finished,
            tyre_tread_pct=tele["tread"], tyre_compound=tele["compound"],
            extra={"new_tyres_left": api.get("new_tyres"), "pit_times": api.get("pit_times"),
                   "pit_menu_stop_s": api.get("menu_stop_s"),
                   # The session's rules from the web API (parse_session_rules: the multipliers,
                   # formation laps, length and tyre rules), None until it has answered. The car
                   # book keeps practice figures at 1x and scales them by these (datarun.at_rules).
                   "session_rules": api.get("session_rules"),
                   # The game's weather forecast (parse_forecast: each session's five points, a chance
                   # of rain at each), None until it has answered or when it gives none. Only ever a
                   # chance: it marks plan stints and the brief, never a call (weather.py). With it,
                   # the seconds since it was read (Claude is told how old it is; None without one).
                   "forecast": api.get("forecast"),
                   "forecast_age_s": self._forecast_age(api),
                   # The pit menu as set now (None until it has been read): the fuel ratio and the
                   # energy target, and whether there is a fuel item at all (no: the tank is
                   # filled to energy x ratio).
                   "fuel_ratio_set": menu.get("fuel_ratio"), "fuel_ratio_max": menu.get("fuel_ratio_max"),
                   "energy_target_set_pct": menu.get("energy_target_pct"),
                   "pit_menu_fuel_item": menu.get("fuel_item"),
                   # A car without virtual energy: what its FUEL item is set to, in litres, and the
                   # settings it offers (parse_pit_fuel; None until read, or with no FUEL item).
                   "pit_menu_fuel": api.get("pit_fuel"),
                   # The player's car MODEL (never the entry name: that holds the team's) and its
                   # tank, for the car book (datarun.py). None until the model has been read.
                   "car": tele.get("car"), "capacity_l": tele["capacity_l"],
                   # Team races: the drivers the pit menu lists (one for a solo car), who it is set
                   # to hand over to, who is driving now, and the swap time from the menu's estimate.
                   "team_drivers": crew.get("drivers"), "pit_menu_driver": crew.get("next"),
                   "driver_name": _text(me.mDriverName) or None,
                   "driver_swap_s": swap.get("driver_swap_s"), "swap_alongside": swap.get("swap_alongside"),
                   "no_racing": settling, "sector_ends": outline.sector_ends,
                   # The sector the player's car is in, 1-3, by the game's own sector number (mSector:
                   # CAR_SECTOR), for the local yellow call (yellows.py). None: a value it never gives.
                   "player_sector": CAR_SECTOR.get(int(me.mSector)),
                   # None, never True or False: this game has no full-course yellow (the module notes).
                   "full_course_yellow": None,
                   # The game says the player's lap in progress will not count (track limits and the
                   # like): its sectors are not sector bests. NOT YET SEEN LIVE.
                   "lap_invalid": tele.get("lap_invalid", False),
                   # Track limits (limits.py): the player's points in steps (telemetry), and the steps
                   # in a point and in a penalty (scoring info). NOT YET SEEN LIVE: zeros are taken as
                   # not known (limits off); the radio log records each change.
                   "track_limits_steps": tele.get("track_limits_steps"),
                   "track_limits_steps_per_point": int(info.mTrackLimitsStepsPerPoint),
                   "track_limits_steps_per_penalty": int(info.mTrackLimitsStepsPerPenalty),
                   # Penalties still to serve (mNumPenalties), and the kind and reason of the latest
                   # from the scoring stream's results lines, matched by the car's id (penalties.py).
                   # The kind and reason: NOT YET SEEN LIVE (the results file has them).
                   "penalties": penalties, "penalty_kind": pen_kind, "penalty_reason": pen_reason,
                   # The player's last contact and body damage (pitlog.py: contact in the pit lane, a
                   # repair at the stop). The body damage was seen live at Barcelona on 16 December
                   # 2026 (LMGT3): 0 to 1 in a spin on lap 1, 1 to 2 and 2 to 3 in contact on laps 3
                   # and 6, down again at the lap-15 stop that repaired it. The last impact and
                   # contact in the pit lane: NOT YET SEEN LIVE.
                   "blue_flag": me.mFlag == 6, "class_est_lap_s": class_est,
                   "impact_s": tele.get("impact_s"), "impact_force": tele.get("impact_force"),
                   # The tyre temperatures (tyre_temps): THE figure (the inner layer averaged with
                   # the carcass, as CrewChief reads it), what it was made from, each layer, and the
                   # game's optimal (kept as data, not used to judge).
                   "tyre_temps_c": tele.get("tyre_temps_c"), "tyre_temps_from": tele.get("tyre_temps_from"),
                   "tyre_inner_c": tele.get("tyre_inner_c"), "tyre_carcass_c": tele.get("tyre_carcass_c"),
                   "tyre_surface_c": tele.get("tyre_surface_c"), "tyre_optimal_c": tele.get("tyre_optimal_c"),
                   # The brake temperatures (brakes.py): FL FR RL RR in C, from the game's kelvin.
                   "brake_temps_c": tele.get("brake_temps_c"),
                   "damage": tele.get("damage"),
                   # Punctures (punctures.py): the flat flags and the pressures in kPa, FL FR RL RR.
                   "tyre_flat": tele.get("tyre_flat"), "tyre_pressure_kpa": tele.get("tyre_pressure_kpa"),
                   # Lost parts (lostparts.py): each wheel's flag that it has come off, FL FR RL RR, and
                   # the car's own flag that a part of it has come off (the bodywork).
                   "wheel_detached": tele.get("wheel_detached"), "part_detached": tele.get("part_detached"),
                   # The pit limiter (limiter.py): the car has one (mSpeedLimiterAvailable), it is
                   # switched on (mSpeedLimiter), and the car is being driven live: the driver in the
                   # car, not at the monitor (mInRealtime), with the car in the player's own hands
                   # (mControl 0, not the AI's). NOT YET SEEN LIVE.
                   "limiter": {"available": tele.get("limiter_available"), "on": tele.get("limiter_on"),
                               "live": realtime and control == "player"},
                   # The driver in the car, not at the monitor or in the garage screen (mInRealtime: False
                   # stops the counting and the driving calls, model.not_driven), and who has the
                   # player's car: "player", "ai" (its laps are not clean ones) or "online".
                   # NOT YET SEEN LIVE.
                   "in_realtime": realtime, "player_control": control,
                   "penalty_stop_s": pen_stop,
                   # For the race-length forecast: a lap limit if the race has one, the clock on
                   # its own (time_left_s folds the two together), and whether the player's own
                   # race is over (`finished` is also true once the leader has taken the flag).
                   "max_laps": lap_limit, "clock_left_s": clock if clock > 0 else None,
                   # Outside a race, a lap finished at the line after the clock ran out is the player's
                   # finish too (ClockLap). While that lap is driven extra["clock_lap"] is True; from
                   # the update that crossed the line on, extra["clock_lap_done"] is.
                   "player_finished": status != 0 or clock_lap == "done",
                   "clock_lap": clock_lap == "lap", "clock_lap_done": clock_lap == "done",
                   "session": info.mSession, "game_phase": phase, "raining": info.mRaining,
                   "track_temp_c": info.mTrackTemp, "ambient_temp_c": info.mAmbientTemp,
                   "wetness": info.mAvgPathWetness,
                   # Every car's stops (stopwatch.py): the message stream's contact, damage and penalty
                   # lines by slot number (names dropped), and the standings' field names. NOT YET SEEN LIVE.
                   "stream_events": safe_stream(stream, round(et, 2)) if stream else [],
                   "standings_fields": api.get("standings_fields"), **tyre_extra},
            weather=self._weather(info))

    @staticmethod
    def _pit_detail(v: _VehScoring, slot: dict | None) -> dict:
        """What the game shows of one car for its stops (model.CarSnap.pit_detail): the fuel share
        (mFuelFraction, 0 to 255: "fuel or battery"), the pit state, the garage, the penalties still
        to serve, a key for the driver (a salted hash: never the name), who drives it (mControl), and
        from its telemetry slot the wear, dents and model. NOT YET SEEN LIVE for other cars: which of
        these the game fills (the stops file's header records it)."""
        slot = slot or {}
        fuel = int(v.mFuelFraction)
        return {"fuel": round(fuel / 255.0, 4), "pit_state": int(v.mPitState), "garage": bool(v.mInGarageStall),
                "penalties": max(0, int(v.mNumPenalties)), "driver_key": driver_key(_text(v.mDriverName)),
                "control": CONTROL_NAMES.get(int(v.mControl)), "slot": bool(slot),
                "wear": slot.get("wear"), "dents": slot.get("dents"), "model": slot.get("model")}

    @staticmethod
    def _weather(info: _Scoring) -> Weather:
        """The weather from the scoring info, as the game publishes it ten times a second. Rain and
        path wetness are 0..1 (clamped); the wind is the size of the mWind vector, taken as m/s.
        NOT YET SEEN LIVE in rain: how mRaining and the path wetness move, and the wind's unit."""
        wind = None
        if all(finite(x) is not None for x in (info.mWind.x, info.mWind.y, info.mWind.z)):
            wind = math.sqrt(info.mWind.x ** 2 + info.mWind.y ** 2 + info.mWind.z ** 2)
        return Weather(rain=unit(info.mRaining), wetness=unit(info.mAvgPathWetness),
                       wetness_min=unit(info.mMinPathWetness), wetness_max=unit(info.mMaxPathWetness),
                       track_temp_c=finite(info.mTrackTemp), air_temp_c=finite(info.mAmbientTemp),
                       wind_ms=wind, clouds=unit(info.mDarkCloud), source="lmu")

    def _player_values(self, t: _Telem | None) -> dict:
        if t is not None and math.isfinite(t.mFuel) and (t.mFuelCapacity > 0 or t.mFuel > 0):
            energy = None
            raw = float(t.mVirtualEnergy)
            if math.isfinite(raw) and raw > 0:
                self._energy_seen = True
            if self._energy_seen and math.isfinite(raw):
                # A 0..1 fraction. (Guard in case a build reports percent instead.)
                energy = min(100.0, max(0.0, raw * 100.0 if raw <= 1.5 else raw))
            wear = [w.mWear for w in t.mWheel]
            tread = None
            if all(math.isfinite(w) for w in wear) and any(w > 0 for w in wear):
                tread = [min(100.0, max(0.0, w * 100.0)) for w in wear]
            front, rear = _text(t.mFrontTireCompoundName), _text(t.mRearTireCompoundName)
            prev_cap = self._telemetry["capacity_l"] if self._telemetry else 0.0
            self._telemetry = {
                "fuel_l": max(0.0, t.mFuel),
                "capacity_l": t.mFuelCapacity if t.mFuelCapacity > 0 else max(prev_cap, t.mFuel),
                "energy_pct": energy, "tread": tread,
                # The car MODEL (mVehicleModel), for the car book (datarun.py). Never mVehicleName:
                # that is the entry's name, which holds the team's.
                "car": _text(t.mVehicleModel) or None,
                "compound": (front if front == rear or not rear else f"{front} / {rear}") or None,
                "lap_invalid": bool(t.mLapInvalidated),
                # Track limits: the player's points in steps (limits.py). NOT YET SEEN LIVE.
                "track_limits_steps": int(t.mTrackLimitsSteps),
                # The last contact (session time and how hard) and the body damage, for the pit-stop log.
                "impact_s": float(t.mLastImpactET) if math.isfinite(t.mLastImpactET) and t.mLastImpactET > 0 else None,
                "impact_force": float(t.mLastImpactMagnitude) if math.isfinite(t.mLastImpactMagnitude) else None,
                "damage": sum(int(d) for d in t.mDentSeverity),
                # Punctures (punctures.py), FL FR RL RR: the game's flat flag per wheel, and each tyre's
                # pressure in kPa (None where the figure is not a number). NOT YET SEEN LIVE on a puncture.
                "tyre_flat": [bool(w.mFlat) for w in t.mWheel],
                "tyre_pressure_kpa": [float(w.mPressure) if math.isfinite(w.mPressure) else None for w in t.mWheel],
                # Lost parts (lostparts.py): each wheel's mDetached, FL FR RL RR, and the car's own
                # mDetached (a part of the car off it). NOT YET SEEN LIVE on a lost wheel or part.
                "wheel_detached": [bool(w.mDetached) for w in t.mWheel], "part_detached": bool(t.mDetached),
                # The pit limiter (limiter.py): on, and whether the car has one. NOT YET SEEN LIVE.
                "limiter_on": bool(t.mSpeedLimiter), "limiter_available": bool(t.mSpeedLimiterAvailable),
                # Brake temperatures (brakes.py), FL FR RL RR in C (mBrakeTemp is in kelvin). NOT YET SEEN LIVE.
                "brake_temps_c": brake_temps(t.mWheel),
                # Tyre temperatures (radio.py), FL FR RL RR in C: THE figure (each point's inner layer
                # averaged with the carcass, else its surface; the three points averaged), the inner
                # layer, the carcass, the surface, and the game's optimal temperature for the tyre.
                # Seen live at Interlagos on 22 December 2026 (LMGT3): see tyre_temps.
                **tyre_temps(t.mWheel)}
        if self._telemetry is None:
            raise SourceNotReady("Session found. Waiting for telemetry from your car: "
                                 "it starts when you are in the car.")
        return self._telemetry

    @staticmethod
    def _clock_left(info: _Scoring) -> float:
        """Seconds left on the session clock; zero or less when it has run out or there is none."""
        left = info.mEndET - info.mCurrentET if info.mEndET > 0 else float(info.mSessionTimeRemaining)
        return left if math.isfinite(left) else 0.0

    def _forecast_age(self, api: dict) -> float | None:
        """Seconds since the forecast in `api` (the web API's values) was read, to a tenth (Claude is
        told how old it is); None with no forecast, no reader, or an age the reader cannot give."""
        if not api.get("forecast") or self._api is None:
            return None
        age = self._api.age("forecast")
        return None if age is None else round(age, 1)

    @staticmethod
    def _time_left(info: _Scoring, vehicles: list) -> float:
        left = LmuSource._clock_left(info)
        if info.mSession >= 10 and 0 < info.mMaxLaps < 100000:      # race with a lap limit
            leader = min(vehicles, key=lambda v: v.mPlace or 999)
            ref = _positive(leader.mBestLapTime) or _positive(leader.mEstimatedLapTime)
            if ref:
                done = max(0, leader.mTotalLaps) + min(1.0, max(0.0, leader.mLapDist / info.mLapDist))
                by_laps = max(0.0, info.mMaxLaps - done) * ref
                left = by_laps if left <= 0 else min(left, by_laps)
        return max(0.0, left)

    def _learn_sectors(self, car: int, sector: int, frac: float) -> None:
        """Find where sectors 1 and 2 end from where cars' sector numbers change.

        mSector is 1 in sector 1, 2 in sector 2 and 0 in sector 3. Samples arrive a few
        times a second, so the earliest point seen just after a change is the boundary.
        """
        prev = self._sector.get(car)
        self._sector[car] = sector
        which = 0 if (prev, sector) == (1, 2) else 1 if (prev, sector) == (2, 0) else None
        if which is None or not 0.03 < frac < 0.99:
            return
        seen = self._sector_seen
        if seen[which] is None or frac < seen[which]:
            seen[which] = frac
            if seen[0] is not None and seen[1] is not None and seen[0] < seen[1]:
                ends = [round(seen[0], 4), round(seen[1], 4)]
                if ends != self._outline.sector_ends:
                    self._outline.sector_ends = ends
                    self._outline.rev += 1
                    self._outline.save()


# -- diagnostics --------------------------------------------------------------

def _report() -> None:
    """Print what the reader sees, once a second, to check against the game's own screens."""
    print(f"Expected layout: {sizeof(_Layout)} bytes  (wheel {sizeof(_Wheel)}, telemetry {sizeof(_Telem)}, "
          f"vehicle scoring {sizeof(_VehScoring)}, scoring {sizeof(_Scoring)})")
    src = LmuSource(cache_dir=None)
    said = None
    while True:
        try:
            generic, scoring, telem, size, compounds = read_raw()
            snap = src._snapshot(scoring, telem, compounds)
        except SourceNotReady as exc:
            if str(exc) != said:
                said = str(exc)
                print(said)
                if said == REPLAY:               # what the replay rule was read from, to check it live
                    n = min(max(0, scoring.scoringInfo.mNumVehicles), MAX_VEHICLES)
                    cars = [scoring.vehScoringInfo[i] for i in range(n)]
                    print(f"  replay: realtime {scoring.scoringInfo.mInRealtime}  player cars' mControl "
                          f"{[int(v.mControl) for v in cars if v.mIsPlayer]}  every mControl seen "
                          f"{sorted({int(v.mControl) for v in cars})}")
            time.sleep(1.0)
            continue
        said = None
        info = scoring.scoringInfo
        me = next(c for c in snap.cars if c.id == snap.player_id)
        classes = sorted({_text(scoring.vehScoringInfo[i].mVehicleClass) for i in range(info.mNumVehicles)})
        print(f"\nmapping {size} bytes | game version {generic.gameVersion} | {snap.track_name} "
              f"{snap.track_length_m:.0f} m | session {info.mSession} phase {info.mGamePhase} | "
              f"{len(snap.cars)} cars | raw classes {classes}")
        print(f"  time: ET {info.mCurrentET:.1f}  EndET {info.mEndET:.1f}  SessionTimeRemaining "
              f"{info.mSessionTimeRemaining:.1f}  -> left {snap.time_left_s:.1f} s   max laps {info.mMaxLaps}")
        print(f"  flags: phase {info.mGamePhase} yellow state {info.mYellowFlagState} raw sector flags "
              f"{list(info.mSectorFlag)} -> {snap.flag} {snap.yellow_sectors}   sector ends {snap.extra['sector_ends']}")
        print(f"  you: #{me.number} {me.driver} [{me.cls}] P{me.place} lap {me.laps + 1} "
              f"{me.lap_frac * 100:.1f}% {me.speed_kph * 0.621371:.0f} mph pit={me.in_pit} "
              f"last {me.last_lap_s} best {me.best_lap_s} sectors {me.last_sectors} "
              f"this lap {me.cur_sectors} lap invalid {snap.extra['lap_invalid']} counts {me.lap_counts} "
              f"last lap counts {me.last_lap_counts}")
        print(f"  track limits (raw): steps {snap.extra['track_limits_steps']}  steps a point "
              f"{info.mTrackLimitsStepsPerPoint}  steps a penalty {info.mTrackLimitsStepsPerPenalty}")
        if telem is not None:
            print(f"  raw telemetry: fuel {telem.mFuel:.2f} / {telem.mFuelCapacity:.1f} L   virtual energy "
                  f"{telem.mVirtualEnergy:.4f}   wear {[round(w.mWear, 4) for w in telem.mWheel]}   "
                  f"compound {_text(telem.mFrontTireCompoundName)!r}")
        print(f"  app sees: fuel {snap.fuel_l:.2f} L  energy {snap.energy_pct}  tread {snap.tyre_tread_pct}  "
              f"compound {snap.tyre_compound}   outline {len(src.track_outline())} points "
              f"{'complete' if src.track_extra()['complete'] else 'recording'}")
        if src._api is None:
            src._api = _WebApi(WEB_API_PORT)
            src._api.start()
        print(f"  web API: new tyres left {snap.extra['new_tyres_left']}  pit times {snap.extra['pit_times']}  "
              f"stop as set in the pit menu {snap.extra['pit_menu_stop_s']} s")
        rules = snap.extra.get("session_rules") or {}
        print(f"  session rules (rest/sessions): {({k: v for k, v in rules.items() if k != 'said'}) or 'not read'}  "
              f"the game's words {rules.get('said')}")
        print(f"  pit menu: fuel item {snap.extra['pit_menu_fuel_item']}  fuel ratio {snap.extra['fuel_ratio_set']} "
              f"(menu up to {snap.extra['fuel_ratio_max']})  energy target {snap.extra['energy_target_set_pct']}%")
        fuel_menu = snap.extra.get("pit_menu_fuel") or {}
        print(f"  pit menu FUEL: {fuel_menu.get('text')!r} = {fuel_menu.get('set_l')} L "
              f"({'to add' if fuel_menu.get('add') else 'fill to'}; menu up to {fuel_menu.get('top_l')} L)")
        print(f"  team: drivers {snap.extra['team_drivers']}  driving {snap.extra['driver_name']}  menu DRIVER "
              f"{snap.extra['pit_menu_driver']}  swap {snap.extra['driver_swap_s']} s "
              f"(alongside fuel: {snap.extra['swap_alongside']})")
        print(f"  damage: dents {snap.extra['damage']} (raw {list(telem.mDentSeverity) if telem is not None else None})  "
              f"last impact at {snap.extra['impact_s']} s, size {snap.extra['impact_force']}  repair adds "
              f"{snap.extra.get('pit_repair_s', 'nothing')} s  menu DAMAGE set to repair {snap.extra['repair_set']}")
        print(f"  car condition (RepairAndRefuel wearables, the game's figures, scale not known): "
              f"{snap.extra.get('condition') or 'not read'}")
        print(f"  punctures: flat {snap.extra['tyre_flat']}  pressure kPa {snap.extra['tyre_pressure_kpa']}")
        print(f"  brakes: {snap.extra['brake_temps_c']} C (raw mBrakeTemp K "
              f"{[round(w.mBrakeTemp, 1) for w in telem.mWheel] if telem is not None else None})")
        print(f"  lost parts: wheels off {snap.extra['wheel_detached']}  bodywork off {snap.extra['part_detached']}")
        print(f"  pit limiter: {snap.extra['limiter']} (raw mSpeedLimiter {telem.mSpeedLimiter if telem is not None else None}"
              f"  available {telem.mSpeedLimiterAvailable if telem is not None else None}  active (not read) "
              f"{telem.mSpeedLimiterActive if telem is not None else None}  realtime {info.mInRealtime})")
        print(f"  driving: in realtime {snap.extra['in_realtime']} (raw mInRealtime {info.mInRealtime})  "
              f"player's car driven by {snap.extra['player_control']}")
        w = snap.weather
        print(f"  weather (raw): mRaining {info.mRaining:.3f}  wetness min/avg/max {info.mMinPathWetness:.3f} / "
              f"{info.mAvgPathWetness:.3f} / {info.mMaxPathWetness:.3f}  track {info.mTrackTemp:.1f} C  air "
              f"{info.mAmbientTemp:.1f} C  dark cloud {info.mDarkCloud:.2f}  cloud coverage {info.mCloudCoverage}  "
              f"wind ({info.mWind.x:.2f}, {info.mWind.y:.2f}, {info.mWind.z:.2f}) -> {None if w.wind_ms is None else round(w.wind_ms, 2)} (m/s?)")
        named = sorted((k, v.get("compound")) for k, v in compounds.items() if v.get("compound"))
        worn = sum(1 for v in compounds.values() if v.get("wear"))
        print(f"  other cars (stops): {worn} slots with wear, fuel shares "
              f"{[c.pit_detail.get('fuel') for c in snap.cars[:6] if c.pit_detail]}  pit states "
              f"{sorted({c.pit_detail.get('pit_state') for c in snap.cars if c.pit_detail})}  stream "
              f"{snap.extra.get('stream_events')}  standings fields {snap.extra.get('standings_fields')}")
        print(f"  compounds: {len(named)} of {len(snap.cars)} cars name one {named[:8]}{' ...' if len(named) > 8 else ''}  "
              f"available {snap.extra.get('compounds_available')}  new offered {snap.extra.get('compounds_new_offered')}  "
              f"pit menu tyres {snap.extra.get('pit_menu_tyres', 'not read')} "
              f"(options {snap.extra.get('pit_menu_tyre_options')}, mixed {snap.extra.get('pit_menu_tyres_mixed')})")
        time.sleep(1.0)


if __name__ == "__main__":
    try:
        _report()
    except KeyboardInterrupt:
        pass
