"""A simulated multiclass race that stands in for Le Mans Ultimate.

It produces the same Snapshot the real reader will, including cars that stop
on track (incidents), pit stops, fuel burn and virtual energy for the player.
All drivers and the circuit are made up.
"""
from __future__ import annotations

import math
import random
import time

from .model import CarSnap, Snapshot
from .plans import Assumptions
from .rejoin import RIVAL_SERVICE_S
from .stopwatch import driver_key
from .track import Track
from .weather import Weather, compound_category

CLASSES = {
    # class: (lap time s, fuel L/lap, tank L, energy %/lap or None)
    "Hypercar": (104.0, 3.6, 90.0, 7.4),
    "LMP2": (111.0, 3.1, 75.0, None),
    "LMGT3": (121.0, 2.6, 100.0, 6.1),
}
TYRE_OPTIMAL_C, TYRE_COLD_C, TYRE_WARM_S = 85.0, 35.0, 45.0
TYRE_OFFSETS_C = (4.0, 6.0, -1.0, 1.0)       # FL FR RL RR against the optimum, once warm
GRID = [("Hypercar", 7), ("LMP2", 5), ("LMGT3", 8)]
NAMES = ["Marchetti", "Lindqvist", "Okafor", "Hartmann", "Devereux", "Nakagawa", "Brandt", "Soler",
         "Whitlock", "Petrov", "Azevedo", "Kowalski", "Fontaine", "Reyes", "Halvorsen", "Mbeki",
         "Castellan", "Drummond", "Ishikawa", "Valdez"]
PIT_ENTRY = 0.965
PIT_EXIT = 0.035
PIT_SPEED = 16.7          # m/s, 60 km/h
SECTOR_ENDS = (1 / 3, 2 / 3, 1.0)
TYRE_WEAR = (1.9, 1.6, 1.3, 1.2)   # % tread per lap: FL, FR, RL, RR
TYRE_LIMIT = 25.0                  # change tyres if they would drop below this next stint
# The player's car model, as a game would name it (extra["car"]): made up, one for each class.
CAR_MODELS = {"Hypercar": "Sim Hypercar", "LMP2": "Sim LMP2", "LMGT3": "Sim GT3"}

# Rain (off unless the Simulator is given `weather`). A model to exercise the app, not a claim
# about either game: the numbers are reasoned guesses.
DRY_COMPOUND, WET_COMPOUND = "Medium", "Wet"     # as Le Mans Ultimate's GT3 and Hypercar pit menus name them
DEFAULT_RAIN = 0.6         # rain-at without an intensity
RAIN_RAMP_S = 120.0        # rain builds to its intensity over this long ...
RAIN_DOWN_S = 60.0         # ... and dies away over this long after dry-at
WET_TAU_S = 300.0          # the track takes minutes to wet: wetness closes on its target with this time constant
DRY_RATE = 0.04 / 60.0     # with no rain the track dries this much a second (0.6 to 0 in about 15 minutes)
SECTOR_WET = (0.9, 1.1, 1.0)   # the sectors are not equally wet, so sector times differ
WIND_MS = 3.0

# The player's own spin (off unless the Simulator is given `player_spins`). A model to exercise the
# app's incident handling, not a claim about either game: the numbers are reasoned guesses.
SPIN_AT = 0.5              # where on the lap the car spins, when only the lap is given
SPIN_S = 5.0               # the car crawls for this long ...
SPIN_SPEED = 3.0           # ... at this speed, m/s (about 11 km/h: well under the 25 km/h a stop is read from)
SPIN_LUMP_PCT = (8.0, 2.0, 5.0, 1.0)   # tread lost in the spin, FL FR RL RR (uneven: the front left flat-spotted)
SPIN_DAMAGE = 3            # dent points added (Le Mans Ultimate's damage, 0..16)
SPIN_IMPACT = 4000.0       # the impact's size, as Le Mans Ultimate's mLastImpactMagnitude gives it
HIT_WEAR = 1.2             # the hit corner (front left) wears this much faster until new tyres
REPAIR_S_PER_DENT = 5.0    # each dent point adds this much to the next stop, which repairs it all
MAX_DAMAGE = 16


def slick_loss(w: float) -> float:
    """Share of lap time lost on slicks at this wetness (0 when dry)."""
    return 0.35 * w ** 1.3


def wet_loss(w: float) -> float:
    """Share of lap time lost on wets: 4.5 % slower on a dry track. The two cross near w = 0.29."""
    return 0.045 + 0.08 * w


def lap_loss(cat: str, w: float) -> float:
    return wet_loss(w) if cat == "wet" else slick_loss(w)


def parse_spins(spec) -> list[tuple[int, float]]:
    """'12' -> [(12, 0.5)]; '12,30' -> [(12, 0.5), (30, 0.5)]; '12:0.3' -> [(12, 0.3)].

    LAP is the lap the player's car spins on (1 = the first lap), FRAC how far round it (0.05 to
    0.95, default SPIN_AT). Also takes a list of laps or (lap, frac) pairs, as the Simulator's
    `player_spins` does. Sorted by lap. A bad part raises ValueError naming it."""
    if spec is None:
        raise ValueError("no spin given: use lap numbers such as 12 or 12,30")
    parts = [p.strip() for p in str(spec).split(",")] if isinstance(spec, str) else list(spec)
    out: list[tuple[int, float]] = []
    for part in parts:
        try:
            if isinstance(part, str):
                bits = [b.strip() for b in part.split(":")]
                if len(bits) not in (1, 2) or not bits[0].isdigit():
                    raise ValueError
                lap, frac = int(bits[0]), float(bits[1]) if len(bits) == 2 else SPIN_AT
            elif isinstance(part, (tuple, list)) and len(part) == 2:
                lap, frac = part
                if isinstance(lap, bool) or float(lap) != int(lap):
                    raise ValueError
                lap, frac = int(lap), float(frac)
            elif isinstance(part, (int, float)) and not isinstance(part, bool) and float(part) == int(part):
                lap, frac = int(part), SPIN_AT
            else:
                raise ValueError
            if lap < 1 or not (math.isfinite(frac) and 0.05 <= frac <= 0.95):
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError(f"bad spin {part!r}: use lap numbers from 1, such as 12 or 12,30 "
                             "(or LAP:0.05-0.95 for where on the lap)") from None
        out.append((lap, frac))
    if not out:
        raise ValueError("no spin given: use lap numbers such as 12 or 12,30")
    return sorted(out)


def parse_weather(spec: str) -> list[tuple[float, str, float]]:
    """'rain-at:20,dry-at:45' -> [(1200.0, 'rain', 0.6), (2700.0, 'dry', 0.0)]. Times are race minutes.

    rain-at:M[:I]  rain starts at minute M, building to intensity I (0..1, default 0.6)
    dry-at:M       the rain stops at minute M
    start-wet:W    the race starts on a track this wet (0..1), every car on wets
    Several, in time order. A bad part raises ValueError naming it."""
    if spec is None or not str(spec).strip():
        raise ValueError("no weather given: use rain-at:MIN[:0-1], dry-at:MIN or start-wet:0-1")
    out: list[tuple[float, str, float]] = []
    for part in str(spec).split(","):
        p = part.strip()
        bits = [b.strip() for b in p.split(":")]
        kind = bits[0].lower()
        try:
            nums = [float(b) for b in bits[1:]]
            if not nums or not all(math.isfinite(x) for x in nums):
                raise ValueError
            if kind == "rain-at" and len(nums) in (1, 2):
                event = (nums[0] * 60.0, "rain", nums[1] if len(nums) == 2 else DEFAULT_RAIN)
                if nums[0] < 0 or not 0.0 < event[2] <= 1.0:
                    raise ValueError
            elif kind == "dry-at" and len(nums) == 1 and nums[0] >= 0:
                event = (nums[0] * 60.0, "dry", 0.0)
            elif kind == "start-wet" and len(nums) == 1 and 0.0 <= nums[0] <= 1.0:
                event = (0.0, "start_wet", nums[0])
            else:
                raise ValueError
        except ValueError:
            raise ValueError(f"bad weather part {p!r}: use rain-at:MIN[:0-1], dry-at:MIN or start-wet:0-1") from None
        if out and event[0] < out[-1][0]:
            raise ValueError(f"bad weather part {p!r}: the parts must be in time order")
        out.append(event)
    return out


class _Car:
    def __init__(self, idx: int, cls: str, rnd: random.Random, is_player: bool):
        lap, burn, tank, eburn = CLASSES[cls]
        self.id = idx
        self.cls = cls
        self.is_player = is_player
        self.number = str(rnd.choice(range(2, 99)) if not is_player else 94)
        self.driver = "You" if is_player else NAMES[idx % len(NAMES)]
        self.pace = lap * rnd.uniform(0.995, 1.02)
        self.lap_target = self.pace
        self.burn = burn * rnd.uniform(0.97, 1.03)
        self.tank = tank
        self.fuel = tank
        self.eburn = eburn
        self.energy = 100.0 if eburn else None
        self.tread = [100.0] * 4
        self.wear = [w * rnd.uniform(0.95, 1.05) for w in TYRE_WEAR]
        self.frac = 0.0
        self.laps = 0
        self.speed = 0.0
        self.in_pit = False
        self.garage = False                    # in its garage, standing (Simulator in_garage, to_garage)
        self.wants_pit = False
        self.stopped_until = -1.0
        self.pit_release = False
        self.pit_stops = 0
        self.pit_take: dict | None = None      # what a locked plan says to take at this stop
        self.incident_at: float | None = None
        self.fade = 0.0                        # s a lap slower per lap of tyre age (Simulator tyre_fade_s)
        self.tyre_age = 0.0                    # laps on these tyres, counted by distance
        self.lap_start = 0.0
        self.sector_start = 0.0
        self.sector_idx = 0
        self.cur_sectors: list[float] = []
        self.last_lap = None
        self.best_lap = None
        self.last_sectors = None
        self.compound = DRY_COMPOUND           # the tyres on the car (rain: see Simulator weather)
        self.next_compound: str | None = None  # what this car will fit at its stop, when it has decided
        self.to_wet_w = self.to_dry_w = None   # wetness at which this car goes to wets / back to slicks
        self.spin_until = -1.0                 # the player's spin (Simulator player_spins): crawling until then
        # Set by the spin, cleared once a snapshot has shown the crawl: at a high playback speed a
        # poll can step past the whole SPIN_S, so the next snapshot shows the crawl speed instead of
        # the car's speed by then. Only what the snapshot says: the race itself is not changed.
        self.spin_unseen = False
        self.damage = 0                        # dent points, 0..16, repaired at the next stop
        self.impact_at: float | None = None    # the last impact: session time and size
        self.impact_force: float | None = None
        self.base_wear: list[float] | None = None   # the wear before a hit made the front left wear faster

    def clone(self) -> "_Car":
        """A copy that shares nothing that changes (see Simulator player_spins: the car as it would
        have gone on without the spin)."""
        c = object.__new__(_Car)
        c.__dict__.update(self.__dict__)
        c.tread, c.wear, c.cur_sectors = list(self.tread), list(self.wear), list(self.cur_sectors)
        c.pit_take = dict(self.pit_take) if self.pit_take else self.pit_take
        c.base_wear = list(self.base_wear) if self.base_wear else self.base_wear
        return c

    @property
    def cat(self) -> str:
        return compound_category(self.compound)

    @property
    def total(self) -> float:
        return self.laps + self.frac

    def laps_left(self) -> float:
        fuel_laps = self.fuel / self.burn
        if self.energy is not None:
            return min(fuel_laps, self.energy / self.eburn)
        return fuel_laps


class Simulator:
    """`fuel_ratio` (off by default): the player's car works like Le Mans Ultimate's GT3, whose
    pit menu has no fuel item. A stop fills the tank to the energy target x the fuel ratio set
    in the menu (and the race starts on 100% x the ratio), and the snapshot says what the menu
    is set to, as the game's web API does. With `follow_ratio` the simulated driver sets the
    ratio a locked plan's stop asks for; without it the menu stays at `fuel_ratio`.

    Other cars already stop when their own fuel or energy runs low. `rival_stops` (off by
    default) sends cars in as well: {car id: [laps]}, pitting at the end of each of those laps.

    `exact_pits` (off by default): a stop takes exactly as long as the app's own sums say, so
    where the player comes out (rejoin.py) can be checked against where it does. The player
    stands still for what it takes, worked out as plans.py works it out with the default
    Assumptions (fuel hose and litres, or energy, whichever is longer, plus four tyres); other
    cars stand still for rejoin.RIVAL_SERVICE_S; and the snapshot gives the time this circuit's
    pit lane costs the player (`pit_times`), as the game's web API gives its pit timing. With
    `exact_rival_pits` as well, the other cars stand for what they take too (a full tank, full
    energy, new tyres if worn), timed the same way.

    Lap time that changes in a stint (all off by default, for the undercut, undercut.py):
    `tyre_fade_s` makes every car slower by about that much a lap for each lap on its tyres
    (each car 0.85 to 1.15 times it, from a random draw of its own so the race is otherwise the
    same race; a test may set `car.fade` itself); `cold_tyre_s` adds that much to the lap on
    which a new set is fitted; `fuel_s_per_l` adds that much a lap for each litre on board; and
    `tyre_wear` scales every car's tyre wear (2.0 wears them out twice as fast).

    `team` (off by default): the player's car is a team car with these drivers, the first one
    starting. The snapshot lists them as Le Mans Ultimate's pit menu does (`team_drivers`) and
    names the driver in the car. At a stop where the locked plan says `swap_to`, that driver
    takes over in the box (unless `follow_swaps` is False); with `exact_pits` the swap then
    takes plans.Assumptions().driver_swap_s, alongside the fuel and energy. With nothing locked,
    a team car's driver does what the screen recommends (see advise()), swaps included.

    `weather` (off by default): rain, as parse_weather reads it ("rain-at:20,dry-at:45", race
    minutes). The track wets over minutes while it rains and dries slowly after, a little
    differently in each sector, with a drying line. Every car is on "Medium" (slicks) or "Wet"
    (`compound`, as the snapshot gives it for every car): slicks lose 0.35 x wetness^1.3 of their
    lap time, wets 4.5 % + 8 % x wetness, so they cross near 0.29. Wets wear up to 4x faster on a
    track drier than 0.3, slicks less in the wet, and the cars burn a little less fuel. Each other
    car draws, from a random draw of its own (so a race with no weather is the same race), the
    wetness at which it goes to wets and back, and pits for them when that comes (so cars change
    on different laps, both ways). `compound_stops` ({car id: {lap: "Wet"}}) sends a car in to fit
    a compound at the end of that lap, as rival_stops does. The player fits a stop's
    take["compound_name"] when the take has one, and keeps its tyres' compound otherwise.
    `follow_calls` (for scenarios and tests): with nothing locked, the simulated driver pits this
    lap when the screen's crossover says "box" (see advise()).

    `player_spins` (off by default): the player's car spins on these laps (a list of laps, or of
    (lap, frac) for where on the lap; parse_spins reads "12,30"). At that point it crawls below
    25 km/h for SPIN_S, loses an uneven lump of tread (SPIN_LUMP_PCT: front left most), takes
    SPIN_DAMAGE dent points (extra "damage", as Le Mans Ultimate gives it, with "impact_s" and
    "impact_force"), and the front left wears HIT_WEAR times as fast until new tyres. The next
    stop repairs the damage and stands REPAIR_S_PER_DENT a dent point longer; the snapshot always
    gives "pit_repair_s" (as the game's pit estimate would: 0 with nothing to repair) and
    "repair_set" True. However fast the playback, the first snapshot after a spin shows the car
    at the crawl (a poll can step past all of SPIN_S), so the spin is never read as contact. No
    random draws: and from the first spin on, a copy of the player's car that did not spin goes
    on drawing from the race's random stream as the player would have, while the player draws
    from its own, so with nothing locked every other car runs exactly as without the spin.

    For the undercut's outcome tests (all off by default; the race is otherwise the same race):
    `grid` ([(class, cars)], the player the third car of the first class) in place of GRID;
    `pace_spread` (every car's pace the class's lap time x 1 +/- up to this share, from a draw of
    its own); `lap_noise` ((low, high): each lap's share of the pace, (0.992, 1.012) by default);
    `pit_lane_s` (the pit speed limit set so the lane costs the player about this long);
    `rival_plans` ({car id: {"stand": (low, high) s stood at each stop, from a draw of its own;
    "tyres": False to keep the tyres, a fuel-only stop}}); and `game_estimate` (the snapshot gives
    the pit menu's estimate of the stop as set now, its parts as Le Mans Ultimate gives them, and
    the player stands exactly that: the crew does what the menu says; no pit lane figure is sent).

    For the practice data run (datarun.py; all off by default, the race is otherwise the same race):
    `session` (a number as Le Mans Ultimate gives it, 1 = practice, 10 and up = a race: the snapshot
    then says which session this is, and `race_minutes` is its length; without it the snapshot says
    nothing and the app takes a race); `in_garage` (the player's car starts in its garage, standing,
    with no lap begun, instead of on the grid) with leave_garage() to drive out on a chosen load;
    and to_garage(), the player going back to the garage by the menu from wherever the car is. The
    snapshot always names the player's car model (extra "car", made up: CAR_MODELS) and the tank
    (extra "capacity_l")."""

    def __init__(self, race_minutes: float = 120.0, speed: float = 1.0, seed: int | None = None,
                 fuel_ratio: float | None = None, follow_ratio: bool = True,
                 rival_stops: dict[int, list[int]] | None = None, exact_pits: bool = False,
                 exact_rival_pits: bool = False, tyre_fade_s: float = 0.0, cold_tyre_s: float = 0.0,
                 fuel_s_per_l: float = 0.0, tyre_wear: float = 1.0,
                 team: list[str] | tuple[str, ...] | None = None, follow_swaps: bool = True,
                 weather: str | None = None, compound_stops: dict[int, dict[int, str]] | None = None,
                 follow_calls: bool = False, player_spins=None, grid: list[tuple[str, int]] | None = None,
                 pace_spread: float | None = None, lap_noise: tuple[float, float] | None = None,
                 pit_lane_s: float | None = None, rival_plans: dict[int, dict] | None = None,
                 game_estimate: bool = False, session: int | None = None, in_garage: bool = False):
        events = parse_weather(weather) if weather else None    # checked first: a bad spec starts nothing
        # The player's spins (see the class notes), checked first too. [] = the damage model on, no spin.
        self._spins = parse_spins(player_spins) if player_spins else ([] if player_spins is not None else None)
        self._ghost: _Car | None = None          # the player's car as it would have gone on without the spin
        self._player_rnd: random.Random | None = None    # the player's own draws, from the first spin on
        self._spin_seed = seed
        self.rnd = random.Random(seed)
        self.team = list(team) if team else None
        self.follow_swaps = follow_swaps
        self.fuel_ratio = fuel_ratio             # the pit menu's FUEL RATIO; None = a car with a fuel item
        self.follow_ratio = follow_ratio
        self.rival_stops = {k: set(v) for k, v in (rival_stops or {}).items()}
        self.exact_pits = exact_pits
        self.exact_rival_pits = exact_rival_pits
        self.cold_tyre_s = cold_tyre_s
        self.fuel_s_per_l = fuel_s_per_l
        self._pace_effects = bool(tyre_fade_s or cold_tyre_s or fuel_s_per_l)
        self.energy_target = 100                 # the pit menu's VIRTUAL ENERGY target, %
        self.track = Track()
        self.duration = race_minutes * 60.0
        self.speed = speed
        self.t = 0.0
        self.finished = False
        self.cars: list[_Car] = []
        idx = 0
        grid = grid or GRID
        for cls, count in grid:
            for j in range(count):
                self.cars.append(_Car(idx, cls, self.rnd, is_player=(cls == grid[0][0] and j == 2)))
                idx += 1
        self.player = next(c for c in self.cars if c.is_player)
        # The undercut's outcome tests (all off by default: the race is otherwise the same race).
        self.lap_noise = tuple(lap_noise) if lap_noise else (0.992, 1.012)
        self.rival_plans = {int(k): dict(v) for k, v in (rival_plans or {}).items()}
        self.game_estimate = game_estimate
        self._seed = seed
        if pace_spread is not None:              # its own draw: the main one is left as it was
            own = random.Random(f"pace spread {seed}") if seed is not None else random.Random()
            for car in self.cars:
                car.pace = car.lap_target = CLASSES[car.cls][0] * (1.0 + own.uniform(-pace_spread, pace_spread))
        if self.team:
            self.player.driver = self.team[0]
        if tyre_fade_s:                          # its own draw: the main one is left as it was
            own = random.Random(f"tyre fade {seed}") if seed is not None else random.Random()
            for car in self.cars:
                car.fade = tyre_fade_s * own.uniform(0.85, 1.15)
        if tyre_wear != 1.0:
            for car in self.cars:
                car.wear = [w * tyre_wear for w in car.wear]
        if fuel_ratio is not None:
            if self.player.energy is None:
                raise ValueError("a fuel ratio needs a car with virtual energy")
            self.player.fuel = min(self.player.tank, self.player.energy * fuel_ratio)
        self.orders: dict | None = None          # the driver's locked plan, see follow()
        self.advice: dict | None = None          # the recommended next stop, see advise()
        # Stagger the grid behind the line so cars do not start on top of each other.
        numbers = self.rnd.sample([n for n in range(2, 99) if n != 94], len(self.cars))
        for i, car in enumerate(self.cars):
            car.frac = 1.0 - 0.004 * (i + 1)
            car.laps = -1
            if not car.is_player:
                car.number = str(numbers[i])
        # The practice data run (see the class notes): which session this is, and the player in the garage.
        self.session = None if session is None else int(session)
        if in_garage:
            p = self.player
            p.garage = p.in_pit = True
            p.frac, p.laps = 0.0, 0
        self._pit_speed: float | None = None     # None: the module's PIT_SPEED, read when used
        if pit_lane_s is not None:               # the pit speed limit that makes the lane cost this long
            lo, hi = 2.0, 60.0
            for _ in range(40):
                self._pit_speed = (lo + hi) / 2
                lo, hi = (lo, self._pit_speed) if self.pit_lane_loss_s(self.player) < pit_lane_s else (self._pit_speed, hi)
        self.lane_loss_s = self.pit_lane_loss_s(self.player)
        # Rain: everything below is off without `weather`, and draws only from its own Random.
        self.compound_stops = {k: {int(lap): str(name) for lap, name in v.items()}
                               for k, v in (compound_stops or {}).items()}
        self.follow_calls = follow_calls
        self._xo_box = False                     # the screen's crossover says box (follow_calls)
        self._xo_take: dict | None = None
        self._xo_follow = False                  # ... or says change at the next stop: follow the screen's stop
        self._weather = events
        self.rain = self.wet = 0.0               # rain and the track's mean wetness, 0..1
        self._rain_target = self._rain_peak = 0.0
        if events is not None:
            own = random.Random(f"weather {seed}") if seed is not None else random.Random()
            for car in self.cars:
                car.to_wet_w = own.uniform(0.20, 0.40)
                car.to_dry_w = own.uniform(0.15, 0.30)
            if events and events[0][1] == "start_wet":
                self.wet = events.pop(0)[2]
                for car in self.cars:
                    car.compound = WET_COMPOUND
        self._wall = time.monotonic()

    @property
    def pit_speed(self) -> float:
        """The pit speed limit (m/s): set by `pit_lane_s`, else the module's PIT_SPEED as it is now."""
        got = getattr(self, "_pit_speed", None)
        return PIT_SPEED if got is None else got

    def pit_lane_loss_s(self, car: _Car) -> float:
        """Seconds the pit lane costs a car against staying out at its usual pace: from the pit
        entry round to the pit exit at the speed limit, not counting the time stood still."""
        n = 400
        span = (1.0 - PIT_ENTRY) + PIT_EXIT
        ds = span / n * self.track.length
        lost = 0.0
        for i in range(n):
            v = self.track.speed_factor(PIT_ENTRY + (i + 0.5) * span / n) * self.track.t0 / car.pace
            lost += ds / min(v, self.pit_speed) - ds / v
        return lost

    def _stop_time(self, car: _Car) -> float:
        """exact_pits: seconds stood still for what the car takes (see the class notes)."""
        if not car.is_player and not self.exact_rival_pits:
            return RIVAL_SERVICE_S
        return self._stop_parts(car, car.pit_take if car.is_player else None)["total"]

    def _stop_parts(self, car: _Car, take: dict | None) -> dict:
        """The time stood still for what the car takes with this `take` (None: a full tank, full
        energy, new tyres if worn), and its parts as Le Mans Ultimate's pit-menu estimate gives them:
        {"total", "fuel", "ve", "tires", "driverSwap"}."""
        a = Assumptions()
        fuel, energy = car.fuel, car.energy
        if car.is_player and self.fuel_ratio is not None:          # as at the release below
            target = int(take["energy_to_pct"]) if take and take.get("energy_to_pct") is not None else 100
            ratio = (float(take["fuel_ratio"]) if take and take.get("energy_to_pct") is not None
                     and self.follow_ratio and take.get("fuel_ratio") is not None else self.fuel_ratio)
            new_energy, new_fuel = max(energy, float(target)), max(fuel, min(car.tank, target * ratio))
        elif take:
            new_fuel = min(car.tank, fuel + take["add_l"])
            new_energy = (max(energy, float(take["energy_to_pct"]))
                          if energy is not None and take.get("energy_to_pct") is not None else energy)
        else:
            new_fuel, new_energy = car.tank, (100.0 if energy is not None else None)
        add = new_fuel - fuel
        fuel_s = a.stationary_s + add / a.refuel_l_per_s if round(add, 1) > 0 else 0.0
        ve_s = (new_energy - energy) / a.energy_pct_per_s if energy is not None else None
        s = fuel_s if ve_s is None else max(fuel_s, ve_s)
        swap_s = 0.0
        if self._swapping(car, take):              # a driver swap, alongside the fuel and energy
            swap_s = a.driver_swap_s
            s = max(s, a.driver_swap_s) if a.swap_with_fuel else s + a.driver_swap_s
        stint = new_fuel / car.burn if new_energy is None else min(new_fuel / car.burn, new_energy / car.eburn)
        worn = min(tr - w * stint for tr, w in zip(car.tread, car.wear)) < TYRE_LIMIT
        change = self._fit(car, take)
        tyres_s = 0.0
        if (change and change != car.compound) or (take["new_tyres"] if take and take.get("new_tyres") is not None
                                                  else worn):
            tyres_s = a.tyre_change_s
        return {"total": s + tyres_s, "fuel": fuel_s, "ve": ve_s, "tires": tyres_s, "driverSwap": swap_s}

    def _fit(self, car: _Car, take: dict | None) -> str | None:
        """The compound a car fits at the stop it is making: the player's from the take; another car's
        as it decided on the way in (or as conditions are now, with rain); None = what it has on."""
        if car.is_player:
            return take.get("compound_name") if take else None
        if car.next_compound:
            return car.next_compound
        return self._rival_choice(car) if self._weather is not None else None

    def _raining(self) -> bool:
        return self.rain >= 0.02

    def _sector_wet(self, frac: float) -> float:
        return min(1.0, max(0.0, self.wet * SECTOR_WET[min(2, int(frac * 3))]))

    def _rival_choice(self, car: _Car) -> str | None:
        """Another car's call: wets once it rains and the track is as wet as this car waits for; back
        to slicks once the rain has stopped and the track is as dry as it waits for."""
        if car.to_wet_w is None:
            return None
        if car.cat != "wet" and self._raining() and self.wet >= car.to_wet_w:
            return WET_COMPOUND
        if car.cat == "wet" and not self._raining() and self.wet <= car.to_dry_w:
            return DRY_COMPOUND
        return None

    def _weather_step(self, h: float) -> None:
        events = self._weather
        while events and events[0][0] <= self.t:
            _t, kind, x = events.pop(0)
            if kind == "rain":
                self._rain_target, self._rain_peak = x, max(self._rain_peak, x)
            elif kind == "dry":
                self._rain_target = 0.0
        if self.rain < self._rain_target:
            self.rain = min(self._rain_target, self.rain + self._rain_target / RAIN_RAMP_S * h)
        elif self.rain > self._rain_target:
            self.rain = max(self._rain_target, self.rain - max(self._rain_peak, 0.05) / RAIN_DOWN_S * h)
        if self._raining():
            target = min(1.0, 0.35 + 0.65 * self.rain)
            self.wet += (target - self.wet) * min(1.0, h / WET_TAU_S)
        else:
            self.wet = max(0.0, self.wet - DRY_RATE * h)

    def _use_wet(self, car: _Car, k: float, used: float) -> None:
        """Fuel, energy and tyres used over `used` of a lap, with rain (see the class notes)."""
        w = self._sector_wet(car.frac)
        car.fuel = max(0.0, car.fuel - car.burn * k * used * (1.0 - 0.08 * w))
        if car.energy is not None:
            car.energy = max(0.0, car.energy - car.eburn * k * used)
        if car.cat == "wet":
            more = 1.0 + 3.0 * max(0.0, 0.3 - w) / 0.3       # wets on a drying track wear fast
        else:
            more = 1.0 - 0.5 * min(1.0, w / 0.5)              # slicks in the wet wear less
        car.tread = [max(0.0, tr - wr * more * used) for tr, wr in zip(car.tread, car.wear)]

    def _swapping(self, car: _Car, take: dict | None) -> bool:
        """The player's team car hands over at this stop, as the locked plan says."""
        return bool(car.is_player and self.team and self.follow_swaps and take and take.get("swap_to"))

    # -- stepping ---------------------------------------------------------
    def _tyre_temps(self, p) -> list[float]:
        """The player's tyre temperatures: cold on new tyres (and at the start), warming to the
        optimum (with a little each side: the fronts run hotter) over about a lap, cooling in the pits."""
        last = getattr(self, "_tt", None)
        if last is None or sum(p.tread) > self._tt_tread + 20.0:
            last = self._tt = [TYRE_COLD_C] * 4                # new tyres, or the start
            self._tt_t = self.t
        dt = max(0.0, self.t - self._tt_t)
        self._tt_t, self._tt_tread = self.t, sum(p.tread)
        k = 1.0 - math.exp(-dt / TYRE_WARM_S)
        aim = [TYRE_COLD_C + 5.0] * 4 if p.in_pit else [TYRE_OPTIMAL_C + o for o in TYRE_OFFSETS_C]
        self._tt = [t + (a - t) * k for t, a in zip(last, aim)]
        return [round(t, 1) for t in self._tt]

    def _brake_temps(self, p) -> list[float]:
        """The player's brake temperatures (brakes.py), made up for the demo: rising and falling with
        the braking zones on track (the fronts hotter), always well inside the window (never cold at
        speed, never cooking), cooler in the pits."""
        if p.in_pit:
            return [230.0, 235.0, 190.0, 195.0]
        wave = 0.5 + 0.5 * math.sin(self.t / 7.0)
        return [round(380.0 + 260.0 * wave + o, 1) for o in (0.0, 12.0)] + \
               [round(300.0 + 200.0 * wave + o, 1) for o in (0.0, 8.0)]

    def poll(self) -> Snapshot:
        now = time.monotonic()
        self.step((now - self._wall) * self.speed)
        self._wall = now
        return self.snapshot()

    def follow(self, orders: dict | None) -> None:
        """Make the simulated driver obey the locked plan: when to pit, what to take, burn target."""
        self.orders = orders

    def advise(self, next_stop: dict | None, crossover: dict | None = None) -> None:
        """The next stop the screen shows (state["next_stop"]). Only a team car's driver uses it,
        and only with nothing locked: it pits when and as the recommended plan says, so the swap
        the screen asks for is made. Otherwise the simulated driver stops when it runs low, as
        it always has (the race is the same race).

        `crossover` (state["crossover"]): with `follow_calls`, when it says call "box" and nothing
        is locked, the simulated driver pits this lap and takes next_stop["take"]; and while it says
        change at the next stop (or box), the driver stops as the recommended plan says, so the stop
        fits the other tyres."""
        n = next_stop or {}
        self.advice = ({"stop_lap": n["lap"], "take": n.get("take"), "fuel_target": None}
                       if n.get("source") == "recommended" and n.get("lap") is not None else None)
        xo = crossover or {}
        self._xo_box = bool(self.follow_calls and xo.get("call") == "box")
        self._xo_take = n.get("take") if self._xo_box else None
        self._xo_follow = bool(self.follow_calls and xo.get("status") in ("next_stop", "box"))

    def to_garage(self) -> None:
        """The player goes back to the garage by the menu, from wherever the car is: at once it is
        standing in its garage, the lap it was on never completed and no pit stop made (a stop under
        way is given up: nothing more goes in). It stays until leave_garage()."""
        p = self.player
        p.garage = p.in_pit = True
        p.frac, p.speed = 0.0, 0.0
        p.wants_pit = p.pit_release = False
        p.pit_take = None
        p.stopped_until = p.spin_until = -1.0
        p.lap_start = p.sector_start = self.t
        p.sector_idx, p.cur_sectors = 0, []

    def leave_garage(self, energy_pct: float | None = None, fuel_l: float | None = None,
                     fuel_ratio: float | None = None, new_tyres: bool = True) -> None:
        """The player drives out of the garage (in_garage, to_garage) on the load set there: virtual
        energy `energy_pct` (100 when not given) with the tank at energy x the fuel ratio (`fuel_ratio`
        sets the menu's ratio first), or for a car with a fuel item `fuel_l` litres (a full tank
        when not given); and a new set of tyres unless `new_tyres` is False. Nothing happens when
        the car is not in the garage."""
        p = self.player
        if not p.garage:
            return
        if fuel_ratio is not None and self.fuel_ratio is not None:
            self.fuel_ratio = float(fuel_ratio)
        if p.energy is not None:
            p.energy = 100.0 if energy_pct is None else min(100.0, max(0.0, float(energy_pct)))
        if p.energy is not None and self.fuel_ratio is not None:
            p.fuel = min(p.tank, p.energy * self.fuel_ratio)
        else:
            p.fuel = p.tank if fuel_l is None else min(p.tank, max(0.0, float(fuel_l)))
        if new_tyres:
            p.tread = [100.0] * 4
            p.tyre_age = 0.0
            if p.base_wear is not None:
                p.wear, p.base_wear = p.base_wear, None
        p.damage = 0
        p.garage = False
        p.lap_start = p.sector_start = self.t
        p.sector_idx, p.cur_sectors = 0, []

    def step(self, dt: float) -> None:
        while dt > 1e-9 and not self.finished:
            h = min(dt, 0.25)
            self._substep(h)
            dt -= h

    def _substep(self, h: float) -> None:
        if self._weather is not None:
            self._weather_step(h)
        for car in self.cars:
            self._move(car, h)
            if car is self.player and self._ghost is not None:
                self._move_ghost(h)              # its draws, in the player's place in the order
        self.t += h
        if self.t >= self.duration:
            self.finished = True

    def _move_ghost(self, h: float) -> None:
        """Move the copy of the player's car that did not spin (player_spins). It changes nothing
        the player's own car or the screen uses: the pit menu values it may set are put back."""
        kept = (self.fuel_ratio, self.energy_target)
        self._move(self._ghost, h)
        self.fuel_ratio, self.energy_target = kept

    def _spin(self, car: _Car, at: float, before: _Car | None) -> None:
        """The player's car spins at `at` on this lap (player_spins): see the class notes."""
        t = self.t
        if self._ghost is None and before is not None:
            self._ghost = before                   # from now on it draws from the race's stream ...
            own = random.Random(f"player spin {self._spin_seed}") if self._spin_seed is not None else random.Random()
            self._player_rnd = own                 # ... and the player from its own
        car.frac = at
        car.speed = 0.0
        car.spin_until = t + SPIN_S
        car.spin_unseen = True                     # the next snapshot shows the crawl, however fast the playback
        car.tread = [max(0.0, tr - lump) for tr, lump in zip(car.tread, SPIN_LUMP_PCT)]
        car.damage = min(MAX_DAMAGE, car.damage + SPIN_DAMAGE)
        car.impact_at, car.impact_force = t, SPIN_IMPACT
        if car.base_wear is None:
            car.base_wear = list(car.wear)
        car.wear[0] = car.base_wear[0] * HIT_WEAR

    def _move(self, car: _Car, h: float) -> None:
        t = self.t
        if car.garage:                           # in its garage until leave_garage (see the class notes)
            car.speed = 0.0
            return
        before = (car.clone() if self._spins and self._ghost is None and car is self.player else None)
        if car.stopped_until > t:
            car.speed = 0.0
            return
        if car.pit_release:                      # pit stop just finished
            car.pit_release = False
            take, car.pit_take = car.pit_take, None
            if car.is_player and self.fuel_ratio is not None:
                # No fuel item: the tank is filled to the energy target x the ratio in the menu.
                if take and take.get("energy_to_pct") is not None:
                    self.energy_target = int(take["energy_to_pct"])
                    if self.follow_ratio and take.get("fuel_ratio") is not None:
                        self.fuel_ratio = float(take["fuel_ratio"])
                else:
                    self.energy_target = 100
                car.energy = max(car.energy, float(self.energy_target))
                car.fuel = max(car.fuel, min(car.tank, self.energy_target * self.fuel_ratio))
            elif take:
                car.fuel = min(car.tank, car.fuel + take["add_l"])
                if car.energy is not None and take.get("energy_to_pct") is not None:
                    car.energy = max(car.energy, float(take["energy_to_pct"]))
            else:
                car.fuel = car.tank
                if car.energy is not None:
                    car.energy = 100.0
            stint = car.laps_left()
            worn = min(tr - w * stint for tr, w in zip(car.tread, car.wear)) < TYRE_LIMIT
            fit = self._fit(car, take)
            car.next_compound = None
            if fit and fit != car.compound:      # another compound: a new set of it
                car.compound = fit
                car.tread = [100.0] * 4
                car.tyre_age = 0.0
            elif (take["new_tyres"] if take and take.get("new_tyres") is not None else worn) and \
                    (self.rival_plans.get(car.id) or {}).get("tyres", True):
                part = take.get("corners") if take else None
                if isinstance(part, list) and 0 < len(part) < 4:
                    # Some corners only ("Front Mediums. Keep Rears."): those new, the others kept.
                    car.tread = [100.0 if w in part else tr for w, tr in zip(("FL", "FR", "RL", "RR"), car.tread)]
                else:
                    car.tread = [100.0] * 4          # (rival_plans "tyres": False keeps them: a fuel-only stop)
                    car.tyre_age = 0.0
            if car.base_wear is not None and car.tread == [100.0] * 4:
                car.wear, car.base_wear = car.base_wear, None    # new tyres: the hit corner is gone
            car.damage = 0                       # the stop repaired it (player_spins)
            car.wants_pit = False
        orders = self.orders if car.is_player else None
        if car.is_player and orders is None and ((self.team and self.follow_swaps) or self._xo_follow):
            orders = self.advice                  # a team car (or a change of tyres called), nothing locked: as the screen says
        rnd = self._player_rnd if self._player_rnd is not None and car is self.player else self.rnd
        k = 1.0                                  # share of normal burn while saving to a target
        if orders and orders.get("fuel_target"):
            k = min(1.0, orders["fuel_target"] / car.burn)
        lap_s = car.lap_target + (1.0 - k) * 100.0 * 0.09
        if self._pace_effects:                    # off by default: the race is otherwise the same race
            lap_s += car.fade * car.tyre_age + self.fuel_s_per_l * car.fuel + \
                (self.cold_tyre_s if car.tyre_age < 1.0 else 0.0)
        if self._weather is not None:             # off by default: the race is otherwise the same race
            lap_s *= 1.0 + lap_loss(car.cat, self._sector_wet(car.frac))
        v = self.track.speed_factor(car.frac) * self.track.t0 / lap_s
        if car.in_pit:
            v = min(v, self.pit_speed)
        if car.spin_until > t:
            v = min(v, SPIN_SPEED)               # getting going again after the spin
        d = v * h / self.track.length
        new = car.frac + d

        if self._spins and car is self.player:
            while self._spins and self._spins[0][0] < car.laps + 1:
                self._spins.pop(0)               # its lap went by (in the pit lane, or before the start)
            if self._spins and self._spins[0][0] == car.laps + 1 and car.frac < self._spins[0][1] <= new:
                at = self._spins.pop(0)[1]
                if not car.in_pit:
                    self._spin(car, at, before)
                    return

        if car.incident_at is not None and car.frac < car.incident_at <= new:
            car.frac = car.incident_at
            car.incident_at = None
            car.stopped_until = t + self.rnd.uniform(6.0, 28.0)
            car.speed = 0.0
            return

        used = d
        if self._weather is None:
            car.fuel = max(0.0, car.fuel - car.burn * k * used)
            if car.energy is not None:
                car.energy = max(0.0, car.energy - car.eburn * k * used)
            car.tread = [max(0.0, tr - w * used) for tr, w in zip(car.tread, car.wear)]
        else:
            self._use_wet(car, k, used)
        car.tyre_age += used

        while car.sector_idx < 2 and new >= SECTOR_ENDS[car.sector_idx]:
            cross = t + h * (SECTOR_ENDS[car.sector_idx] - car.frac) / d
            car.cur_sectors.append(cross - car.sector_start)
            car.sector_start = cross
            car.sector_idx += 1

        if not car.in_pit and 0.90 <= new < PIT_ENTRY and not car.wants_pit:
            laps_to_go = (self.duration - t) / car.pace
            reach = car.laps_left() / k
            if orders and orders.get("stop_lap") is not None:
                # Locked plan: pit on its lap, or sooner only if the car cannot do one more lap.
                on_plan = car.laps + 1 >= orders["stop_lap"]
                if on_plan or reach < 1.02 + (1 - new):
                    car.wants_pit = True
                    car.pit_take = orders.get("take") if on_plan else None
            elif car.is_player and self._xo_box and not orders:
                car.wants_pit = True              # follow_calls: the screen says box for the other tyres
                car.pit_take = self._xo_take
            elif reach < 1.25 + (1 - new) and laps_to_go > reach:
                car.wants_pit = True
            elif car.laps + 1 in self.rival_stops.get(car.id, ()) and not car.is_player:
                car.wants_pit = True              # sent in by the test: see rival_stops
            elif car.laps + 1 in self.compound_stops.get(car.id, {}) and not car.is_player:
                car.wants_pit = True              # sent in by the test for another compound: see compound_stops
                car.next_compound = self.compound_stops[car.id][car.laps + 1]
            elif self._weather is not None and not car.is_player and self._rival_choice(car):
                car.wants_pit = True              # conditions have reached this car's point to change
                car.next_compound = self._rival_choice(car)
        if car.wants_pit and not car.in_pit and car.frac < PIT_ENTRY <= new:
            car.in_pit = True

        if new >= 1.0:
            cross = t + h * (1.0 - car.frac) / d
            new -= 1.0
            if car.laps >= 0:
                car.cur_sectors.append(cross - car.sector_start)
                car.last_lap = cross - car.lap_start
                if len(car.cur_sectors) == 3:
                    car.last_sectors = tuple(car.cur_sectors)
                if not car.in_pit and (car.best_lap is None or car.last_lap < car.best_lap):
                    car.best_lap = car.last_lap
            car.laps += 1
            car.lap_start = car.sector_start = cross
            car.sector_idx = 0
            car.cur_sectors = []
            car.lap_target = car.pace * rnd.uniform(*self.lap_noise)
            if car.in_pit:
                if self._weather is not None and not car.is_player and car.next_compound is None:
                    car.next_compound = self._rival_choice(car)   # in for fuel: the tyres for now's conditions
                stay = rnd.uniform(28.0, 42.0)           # drawn either way: the race is the same race
                plan = self.rival_plans.get(car.id)
                if plan and plan.get("stand"):           # rival_plans: its own stand, from a draw of its own
                    stay = random.Random(f"stand {self._seed} {car.id} {car.pit_stops}").uniform(*plan["stand"])
                exact = self.exact_pits or (car.is_player and self.game_estimate)
                car.stopped_until = cross + (self._stop_time(car) if exact and not (plan and plan.get("stand")) else stay)
                if car.damage:                           # the repair, on top (player_spins)
                    car.stopped_until += REPAIR_S_PER_DENT * car.damage
                car.pit_release = True
                car.pit_stops += 1
                if self._swapping(car, car.pit_take):
                    car.driver = car.pit_take["swap_to"]      # the new driver gets in, in the box
            elif not car.is_player and self.rnd.random() < 0.02:
                spot = self.rnd.choice(self.track.hot_spots)
                car.incident_at = min(0.95, max(0.05, spot + self.rnd.uniform(-0.012, 0.012)))
        if car.in_pit and not car.pit_release and PIT_EXIT <= new < 0.5:
            car.in_pit = False
        car.frac = new
        car.speed = v

    # -- output -----------------------------------------------------------
    def snapshot(self) -> Snapshot:
        order = sorted(self.cars, key=lambda c: -c.total)
        place = {c.id: i + 1 for i, c in enumerate(order)}
        yellow = [False, False, False]
        cars = []
        for c in self.cars:
            stopped = c.stopped_until > self.t and not c.in_pit
            if stopped:
                yellow[min(2, int(c.frac * 3))] = True
            x, y = self.track.xy(c.frac)
            speed = c.speed
            if c.spin_unseen:                    # a spin no snapshot has shown yet: show the crawl once
                speed, c.spin_unseen = min(speed, SPIN_SPEED), False
            cars.append(CarSnap(
                id=c.id, number=c.number, driver=c.driver, cls=c.cls, place=place[c.id],
                laps=max(0, c.laps), lap_frac=c.frac, x=x, y=y, speed_kph=speed * 3.6,
                in_pit=c.in_pit, last_lap_s=c.last_lap, best_lap_s=c.best_lap,
                last_sectors=c.last_sectors, pit_stops=c.pit_stops, lap_start_s=c.lap_start,
                # Sectors 1 and 2 as each is done (none on the grid, before the first lap begins).
                cur_sectors=tuple(c.cur_sectors[:2]) if c.laps >= 0 and c.cur_sectors else None,
                compound=c.compound, compound_from="game",
                # What Le Mans Ultimate shows of every car for its stops, when its slots are filled
                # (stopwatch.py): the fuel (or, with virtual energy, the energy) as a share of the tank,
                # each wheel's wear (1 = new), the dents, and a key for the driver (never the name).
                pit_detail={"fuel": round(c.energy / 100.0 if c.energy is not None else c.fuel / c.tank, 4),
                            "wear": [round(t / 100.0, 4) for t in c.tread], "dents": c.damage, "slot": True,
                            "garage": c.garage, "driver_key": driver_key(c.driver),
                            "control": "player" if c.is_player else "ai"}))
        flag = "finish" if self.finished else ("yellow" if any(yellow) else "green")
        p = self.player
        extra = {"sector_ends": list(SECTOR_ENDS[:2]), "game": "sim",
                 "compounds_available": [DRY_COMPOUND, WET_COMPOUND],
                 # The player's car model (made up) and its tank, for the car book (datarun.py).
                 "car": CAR_MODELS.get(p.cls, f"Sim {p.cls}"), "capacity_l": p.tank,
                 # The player's tyre temperatures (radio.py), as Le Mans Ultimate gives them.
                 "tyre_temps_c": self._tyre_temps(p), "tyre_optimal_c": [TYRE_OPTIMAL_C] * 4,
                 # The player's brake temperatures (brakes.py), in C as lmu_source gives them.
                 "brake_temps_c": self._brake_temps(p),
                 # The pit limiter (limiter.py), as Le Mans Ultimate gives it: the simulated driver has it
                 # on from the pit entry to the pit exit, so Main shows it and nothing is said.
                 "limiter": {"available": True, "on": bool(p.in_pit), "live": True}}
        if self.session is not None:             # which session this is (1 = practice), as Le Mans Ultimate says it
            extra["session"] = self.session
        weather = None
        if self._weather is not None:            # the same keys as the Le Mans Ultimate reader gives
            weather = self.weather()
            extra.update(raining=round(weather.rain, 4), wetness=weather.wetness,
                         track_temp_c=weather.track_temp_c, ambient_temp_c=weather.air_temp_c)
        if self.exact_pits:                      # this circuit's pit lane, as the plans should cost it
            extra["pit_times"] = {"pit_lane_loss_s": round(self.lane_loss_s, 2)}
        if self.game_estimate and not p.in_pit:  # the pit menu's estimate as set now, as Le Mans Ultimate gives it
            o = self.orders or {}
            parts = self._stop_parts(p, o.get("take") if o.get("stop_lap") is not None else None)
            extra["pit_menu_estimate"] = {k: (None if v is None else round(v, 1)) for k, v in parts.items()}
        if self.fuel_ratio is not None:          # the pit menu as the game's web API reports it
            extra.update(fuel_ratio_set=self.fuel_ratio, fuel_ratio_max=1.2,
                         energy_target_set_pct=self.energy_target, pit_menu_fuel_item=False)
        if self.team:                            # the pit menu's DRIVER item, as the game's web API lists it
            extra.update(team_drivers=list(self.team), driver_name=p.driver)
        if self._spins is not None:              # the damage, as Le Mans Ultimate gives it (player_spins)
            # What the repair adds to the next stop, as the game's estimate gives it: 0 with no damage.
            extra.update(damage=p.damage, repair_set=True, pit_repair_s=REPAIR_S_PER_DENT * p.damage)
            if p.impact_at is not None:
                extra.update(impact_s=round(p.impact_at, 2), impact_force=p.impact_force)
        return Snapshot(
            elapsed_s=self.t, time_left_s=max(0.0, self.duration - self.t), flag=flag,
            yellow_sectors=yellow, cars=cars, player_id=p.id, fuel_l=p.fuel,
            fuel_capacity_l=p.tank, energy_pct=p.energy, track_name=self.track.name,
            track_length_m=self.track.length, finished=self.finished,
            tyre_tread_pct=list(p.tread), tyre_compound=p.compound,
            extra=extra, weather=weather)

    def weather(self) -> Weather:
        """The weather as a game would report it: wetness averaged round the lap, with the driest
        and wettest parts (a drying line while it dries)."""
        w = self.wet
        mean = sum(min(1.0, max(0.0, w * k)) for k in SECTOR_WET) / len(SECTOR_WET)
        if self._raining():
            lo, hi = 0.85 * w, min(1.0, 1.15 * w)
        else:          # drying: the racing line first, so a dry line on a damp track (about 0.15 to 0.3)
            lo, hi = max(0.0, 2.0 * w - 0.5), min(1.0, w + min(w, 0.15))
        return Weather(rain=round(self.rain, 4), wetness=round(mean, 4), wetness_min=round(lo, 4),
                       wetness_max=round(hi, 4), track_temp_c=round(30.0 - 8.0 * w, 1),
                       air_temp_c=round(20.0 - 2.0 * self.rain, 1), wind_ms=WIND_MS,
                       clouds=round(min(1.0, 0.3 + self.rain), 3), source="sim")

    def track_outline(self) -> list[list[float]]:
        return self.track.outline()
