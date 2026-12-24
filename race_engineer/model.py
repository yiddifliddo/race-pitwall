"""Data a telemetry source must provide on every poll.

The simulator and the game readers (Le Mans Ultimate, iRacing) all produce these, so
everything downstream (fuel maths, incident detection, the web page) is
identical for simulated and real races.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .weather import Weather


class SourceNotReady(Exception):
    """Raised by a source's poll() when there is nothing to show yet (game not running,
    no session loaded). The message is shown on the screen until data arrives."""


@dataclass
class CarSnap:
    id: int
    number: str
    driver: str
    cls: str                 # "Hypercar", "LMP2", "LMGT3"
    place: int               # overall position, 1 = leader
    laps: int                # completed laps
    lap_frac: float          # 0..1 progress around the current lap
    x: float                 # world position, metres
    y: float
    speed_kph: float
    in_pit: bool
    last_lap_s: float | None = None
    best_lap_s: float | None = None
    last_sectors: tuple[float, float, float] | None = None
    # The sectors done so far on the lap in progress: (s1,) once sector 1 is done, (s1, s2) once
    # sector 2 is. Sector 3 comes with the lap, in last_sectors. None = none done, or not known.
    cur_sectors: tuple[float, ...] | None = None
    pit_stops: int = 0
    lap_start_s: float | None = None   # session time (as Snapshot.elapsed_s) at which the current lap began
    # The game's name for the compound this car is on now ("Medium", "Wet", "Medium / Wet" when front
    # and rear differ), or None when the game does not say (then compounds.CompoundBook infers it).
    compound: str | None = None
    # Where `compound` came from: "game", or "mapped" (iRacing: a car of another model, its compound
    # index read through the player's own car's tyre list, which may not match).
    compound_from: str | None = None
    # Out of the race: "dnf", "dq" or the game's reason (iRacing's ReasonOutStr, e.g. "Disconnected");
    # None while running (or not known).
    out: str | None = None
    # What the source shows of this car for timing and judging its pit stops (stopwatch.py), each key
    # optional (absent or None = not known): "fuel" (0..1 of the tank; Le Mans Ultimate's
    # mFuelFraction, "fuel or battery"), "wear" ([FL, FR, RL, RR], 1 = new: the car's telemetry
    # slot, when the game fills it), "dents" (dent points, the slot again), "slot" (the slot was
    # found and filled), "pit_state" (0 none, 1 request, 2 entering, 3 stopped, 4 exiting),
    # "garage" (in its garage stall), "in_stall" (iRacing: in its pit stall), "penalties" (still to
    # serve), "driver_key" (a short salted hash of the driver now: compared, never saved), "control"
    # ("ai", "online" or "player"), "model" (the car's model). Never a name.
    pit_detail: dict | None = None
    # The game's own timing gaps (Le Mans Ultimate's mLapsBehindLeader / mTimeBehindLeader and
    # mLapsBehindNext / mTimeBehindNext): (whole laps, seconds) behind the overall leader and behind
    # the car one place ahead overall. None when the source does not give a valid figure (iRacing,
    # the simulator, a figure the game has not filled). The engineer uses them in a race only, for two
    # cars of the player's class on the same lap (engineer._game_gap); elsewhere its own estimate.
    behind_leader: tuple[int, float] | None = None
    behind_next: tuple[int, float] | None = None
    # Whether the game counts the car's laps (Le Mans Ultimate's mCountLapFlag, lapcount.py): the lap
    # in progress (False once the game has marked it not to count: track limits, a cut; True while it
    # counts) and the lap completed before it (False: not used for pace, best laps, comparisons,
    # sector bests, the practice data run or the car book). None: not known (an out-lap or an in-lap,
    # the flag not yet seen at "count", the simulator). iRacing gives no such flag: its reader sets
    # False for a lap on which the car left the track (PlayerTrackSurface for the player,
    # CarIdxTrackSurface for the others: OffTrack) or, the player's, with a 1x on it (the incident
    # points up by exactly 1), the app's own inference, and None otherwise.
    lap_counts: bool | None = None
    last_lap_counts: bool | None = None
    # The share of a lap's time the car has used to reach where it is, by the game's own estimate
    # (iRacing: CarIdxEstTime over its class's CarClassEstLapTime), 0..1; None when the source gives
    # none or none that fits the car's place on the lap (Le Mans Ultimate, the simulator). The gaps in
    # seconds use it until the app's own lap profile has a lap (engineer._laps_behind).
    est_frac: float | None = None
    # Where the car is across the road, for the stopped or slow car call (hazards.py): the side, "left",
    # "right" or "middle" (Le Mans Ultimate's mPathLateral against mTrackEdge: hazards.track_place), and
    # whether it is off the track (Le Mans Ultimate: beyond mTrackEdge; iRacing: CarIdxTrackSurface
    # OffTrack, no side). None: not known (the simulator, iRacing's side).
    side: str | None = None
    off_track: bool | None = None


@dataclass
class Snapshot:
    elapsed_s: float
    time_left_s: float
    flag: str                          # "green", "yellow", "finish"
    yellow_sectors: list[bool]
    cars: list[CarSnap]
    player_id: int
    fuel_l: float
    fuel_capacity_l: float
    energy_pct: float | None           # virtual energy, None if the car has none
    track_name: str
    track_length_m: float
    finished: bool = False
    tyre_tread_pct: list[float] | None = None   # FL, FR, RL, RR; 100 = new
    tyre_compound: str | None = None
    # Also read from extra when a source gives them: "sector_ends", "full_course_yellow" (True or
    # False from a game that has one, iRacing; None or absent from a game that has none, Le Mans
    # Ultimate and the simulator: see full_course_yellow below),
    # "no_racing", "session" (10 and up = a race), and "lap_invalid" (the game says the
    # player's lap in progress will not count: Le Mans Ultimate only). For the tyres:
    # "compounds_available" (the game's names for the player's car, e.g. ["Medium", "Wet"]),
    # "new_tyres_by_compound" ({"Medium": 8, ...} single tyres, when the game counts them per
    # compound), "pit_menu_tyres" (the compound set in the pit menu for the next stop; None for
    # "No Change"; the key is absent when not known) and "game" ("lmu", "iracing", "sim").
    # For the player's own incidents and damage (hits.py; each optional, absent = not known):
    # "damage" (dent points 0..16, Le Mans Ultimate and the simulator with player_spins),
    # "impact_s" and "impact_force" (the last impact: session time and size), "pit_repair_s"
    # (seconds the game says the repair adds to the next stop, 0 included = nothing to repair;
    # absent = not known: Le Mans Ultimate's pit estimate whenever it gave a figure, iRacing's
    # PitRepairLeft whenever the build publishes it, the simulator with player_spins),
    # "pit_opt_repair_s" (iRacing's optional repair, PitOptRepairLeft, likewise 0 included),
    # "repair_set" (Le Mans Ultimate's pit menu DAMAGE item: True =
    # repair, False = "Do Not Repair", None = not read), "incident_points" (iRacing's
    # PlayerCarMyIncidentCount, so far in the session) and "tread_live" (False from iRacing,
    # which measures tread only in the pit stall; absent = measured on track).
    extra: dict = field(default_factory=dict)
    # The weather and the track's wetness (weather.py). None when the source gives none.
    weather: Weather | None = None


def full_course_yellow(snap) -> bool:
    """The game has slowed the whole field: a full-course yellow (in iRacing, a caution behind the
    pace car). Only then is a pit stop cheap, a lap no pace lap and an undercut pointless.

    Only the source can say so (extra["full_course_yellow"] True), and only a source whose game
    really slows the field does: iRacing. It is never worked out from the yellow flag or the sector
    lights. Le Mans Ultimate has no safety car and no working full-course yellow, only local yellow
    flags that do not slow the field; up to 0.7.1 a yellow in all three of its sectors at once was
    taken for one, so stops were called cheap and the undercut and cover calls were switched off
    while every car was still at racing speed. There, three lit sectors are three local yellows."""
    return (getattr(snap, "extra", None) or {}).get("full_course_yellow") is True


def pits_closed(snap) -> bool:
    """The game has the pits closed under a full-course caution: iRacing's PitsOpen false while its
    caution is out (extra["pits_open"] False with full_course_yellow). Then a stop is not allowed:
    never cheap, never planned for the yellow and never a box call (only a fuel or energy emergency
    is told to box as soon as they open: pitcalls.py), and the Main and Pit screens say "Pits
    closed". Once they open under the caution a stop is cheap as before. Only the source can say
    so: a game that does not give PitsOpen (Le Mans Ultimate, which has no full-course yellow, the
    simulator) never has the pits closed here."""
    extra = getattr(snap, "extra", None) or {}
    return full_course_yellow(snap) and extra.get("pits_open") is False


def session_kind(extra) -> str:
    """What kind of session this is, in a word for the screens and the logs: "Practice",
    "Qualifying", "Warm-up", "Race" or "Test day". From the source's extra["session"], the number
    Le Mans Ultimate gives (0 test day, 1 to 4 practice, 5 to 8 qualifying, 9 warm-up, 10 and up
    race); iRacing's session type is put into the same numbers by its source. A source that does
    not say is the simulator's race.

    Why it is shown and logged: on 18 December the app failed for a whole qualifying session, and
    nothing on the screens or in the logs said which session a file or a fault belonged to."""
    n = (extra or {}).get("session", 10)
    if isinstance(n, bool) or not isinstance(n, int):
        return "Race"
    if n >= 10:
        return "Race"
    if n == 9:
        return "Warm-up"
    if n >= 5:
        return "Qualifying"
    if n >= 1:
        return "Practice"
    return "Test day"


def has_full_course_yellow(snap) -> bool:
    """The game has full-course yellows at all: its source gives extra["full_course_yellow"] as
    True or False (iRacing). None or absent: it has none (Le Mans Ultimate, the simulator), and
    the screens and the prompts never name one."""
    return isinstance((getattr(snap, "extra", None) or {}).get("full_course_yellow"), bool)


# iRacing: the player not driving the car at all (extra["not_driving"], iracing_source): a replay playing
# (at live time too), a team-mate driving it (a team race), or the car on the track without the player
# in it outside a team race. As at the monitor, nothing is counted from the car, and here no call at all
# is made, in the pit lane too (pitcalls.py); the standings go on and Main says why.
NOT_IN_CAR = ("replay", "team-mate", "not in car")


def not_driven(snap) -> str | None:
    """Why the player's car is not being driven live by the player now, or None (it is, or the source
    does not say). "monitor": the driver is at the monitor or in the garage screen (Le Mans Ultimate's
    mInRealtime 0, extra["in_realtime"] False): nothing is counted from the car (no lap, fuel, wear or
    practice figure) and no driving call is made, while the garage's calls, the pit menu, the plan and
    the brief go on. "ai": the AI is driving the player's car (extra["player_control"] "ai"): its laps
    are not clean ones, quietly (nothing is said about it). iRacing (NOT_IN_CAR, extra["not_driving"],
    with extra["in_realtime"] False): "replay", "team-mate" or "not in car": as "monitor", and no call
    in the pit lane either. A replay gone back in time is never a snapshot at all (its source waits
    instead: lmu_source.REPLAY, iracing_source.REPLAY)."""
    extra = getattr(snap, "extra", None) or {}
    if extra.get("not_driving") in NOT_IN_CAR:
        return extra["not_driving"]
    if extra.get("in_realtime") is False:
        return "monitor"
    if extra.get("player_control") == "ai":
        return "ai"
    return None
