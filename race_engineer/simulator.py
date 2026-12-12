"""A simulated multiclass race that stands in for Le Mans Ultimate.

It produces the same Snapshot the real reader will, including cars that stop
on track (incidents), pit stops, fuel burn and virtual energy for the player.
All drivers and the circuit are made up.
"""
from __future__ import annotations

import random
import time

from .model import CarSnap, Snapshot
from .plans import Assumptions
from .rejoin import RIVAL_SERVICE_S
from .track import Track

CLASSES = {
    # class: (lap time s, fuel L/lap, tank L, energy %/lap or None)
    "Hypercar": (104.0, 3.6, 90.0, 7.4),
    "LMP2": (111.0, 3.1, 75.0, None),
    "LMGT3": (121.0, 2.6, 100.0, 6.1),
}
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
    a team car's driver does what the screen recommends (see advise()), swaps included."""

    def __init__(self, race_minutes: float = 120.0, speed: float = 1.0, seed: int | None = None,
                 fuel_ratio: float | None = None, follow_ratio: bool = True,
                 rival_stops: dict[int, list[int]] | None = None, exact_pits: bool = False,
                 exact_rival_pits: bool = False, tyre_fade_s: float = 0.0, cold_tyre_s: float = 0.0,
                 fuel_s_per_l: float = 0.0, tyre_wear: float = 1.0,
                 team: list[str] | tuple[str, ...] | None = None, follow_swaps: bool = True):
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
        for cls, count in GRID:
            for j in range(count):
                self.cars.append(_Car(idx, cls, self.rnd, is_player=(cls == "Hypercar" and j == 2)))
                idx += 1
        self.player = next(c for c in self.cars if c.is_player)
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
        self.lane_loss_s = self.pit_lane_loss_s(self.player)
        self._wall = time.monotonic()

    def pit_lane_loss_s(self, car: _Car) -> float:
        """Seconds the pit lane costs a car against staying out at its usual pace: from the pit
        entry round to the pit exit at the speed limit, not counting the time stood still."""
        n = 400
        span = (1.0 - PIT_ENTRY) + PIT_EXIT
        ds = span / n * self.track.length
        lost = 0.0
        for i in range(n):
            v = self.track.speed_factor(PIT_ENTRY + (i + 0.5) * span / n) * self.track.t0 / car.pace
            lost += ds / min(v, PIT_SPEED) - ds / v
        return lost

    def _stop_time(self, car: _Car) -> float:
        """exact_pits: seconds stood still for what the car takes (see the class notes)."""
        if not car.is_player and not self.exact_rival_pits:
            return RIVAL_SERVICE_S
        a, take = Assumptions(), (car.pit_take if car.is_player else None)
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
        s = a.stationary_s + add / a.refuel_l_per_s if round(add, 1) > 0 else 0.0
        if energy is not None:
            s = max(s, (new_energy - energy) / a.energy_pct_per_s)
        if self._swapping(car, take):              # a driver swap, alongside the fuel and energy
            s = max(s, a.driver_swap_s) if a.swap_with_fuel else s + a.driver_swap_s
        stint = new_fuel / car.burn if new_energy is None else min(new_fuel / car.burn, new_energy / car.eburn)
        worn = min(tr - w * stint for tr, w in zip(car.tread, car.wear)) < TYRE_LIMIT
        if take["new_tyres"] if take and take.get("new_tyres") is not None else worn:
            s += a.tyre_change_s
        return s

    def _swapping(self, car: _Car, take: dict | None) -> bool:
        """The player's team car hands over at this stop, as the locked plan says."""
        return bool(car.is_player and self.team and self.follow_swaps and take and take.get("swap_to"))

    # -- stepping ---------------------------------------------------------
    def poll(self) -> Snapshot:
        now = time.monotonic()
        self.step((now - self._wall) * self.speed)
        self._wall = now
        return self.snapshot()

    def follow(self, orders: dict | None) -> None:
        """Make the simulated driver obey the locked plan: when to pit, what to take, burn target."""
        self.orders = orders

    def advise(self, next_stop: dict | None) -> None:
        """The next stop the screen shows (state["next_stop"]). Only a team car's driver uses it,
        and only with nothing locked: it pits when and as the recommended plan says, so the swap
        the screen asks for is made. Otherwise the simulated driver stops when it runs low, as
        it always has (the race is the same race)."""
        n = next_stop or {}
        self.advice = ({"stop_lap": n["lap"], "take": n.get("take"), "fuel_target": None}
                       if n.get("source") == "recommended" and n.get("lap") is not None else None)

    def step(self, dt: float) -> None:
        while dt > 1e-9 and not self.finished:
            h = min(dt, 0.25)
            self._substep(h)
            dt -= h

    def _substep(self, h: float) -> None:
        for car in self.cars:
            self._move(car, h)
        self.t += h
        if self.t >= self.duration:
            self.finished = True

    def _move(self, car: _Car, h: float) -> None:
        t = self.t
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
            if take["new_tyres"] if take and take.get("new_tyres") is not None else worn:
                car.tread = [100.0] * 4
                car.tyre_age = 0.0
            car.wants_pit = False
        orders = self.orders if car.is_player else None
        if car.is_player and orders is None and self.team and self.follow_swaps:
            orders = self.advice                  # a team car with nothing locked: as the screen says
        k = 1.0                                  # share of normal burn while saving to a target
        if orders and orders.get("fuel_target"):
            k = min(1.0, orders["fuel_target"] / car.burn)
        lap_s = car.lap_target + (1.0 - k) * 100.0 * 0.09
        if self._pace_effects:                    # off by default: the race is otherwise the same race
            lap_s += car.fade * car.tyre_age + self.fuel_s_per_l * car.fuel + \
                (self.cold_tyre_s if car.tyre_age < 1.0 else 0.0)
        v = self.track.speed_factor(car.frac) * self.track.t0 / lap_s
        if car.in_pit:
            v = min(v, PIT_SPEED)
        d = v * h / self.track.length
        new = car.frac + d

        if car.incident_at is not None and car.frac < car.incident_at <= new:
            car.frac = car.incident_at
            car.incident_at = None
            car.stopped_until = t + self.rnd.uniform(6.0, 28.0)
            car.speed = 0.0
            return

        used = d
        car.fuel = max(0.0, car.fuel - car.burn * k * used)
        if car.energy is not None:
            car.energy = max(0.0, car.energy - car.eburn * k * used)
        car.tread = [max(0.0, tr - w * used) for tr, w in zip(car.tread, car.wear)]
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
            elif reach < 1.25 + (1 - new) and laps_to_go > reach:
                car.wants_pit = True
            elif car.laps + 1 in self.rival_stops.get(car.id, ()) and not car.is_player:
                car.wants_pit = True              # sent in by the test: see rival_stops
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
            car.lap_target = car.pace * self.rnd.uniform(0.992, 1.012)
            if car.in_pit:
                stay = self.rnd.uniform(28.0, 42.0)      # drawn either way: the race is the same race
                car.stopped_until = cross + (self._stop_time(car) if self.exact_pits else stay)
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
            cars.append(CarSnap(
                id=c.id, number=c.number, driver=c.driver, cls=c.cls, place=place[c.id],
                laps=max(0, c.laps), lap_frac=c.frac, x=x, y=y, speed_kph=c.speed * 3.6,
                in_pit=c.in_pit, last_lap_s=c.last_lap, best_lap_s=c.best_lap,
                last_sectors=c.last_sectors, pit_stops=c.pit_stops, lap_start_s=c.lap_start,
                # Sectors 1 and 2 as each is done (none on the grid, before the first lap begins).
                cur_sectors=tuple(c.cur_sectors[:2]) if c.laps >= 0 and c.cur_sectors else None))
        flag = "finish" if self.finished else ("yellow" if any(yellow) else "green")
        p = self.player
        extra = {"sector_ends": list(SECTOR_ENDS[:2])}
        if self.exact_pits:                      # this circuit's pit lane, as the plans should cost it
            extra["pit_times"] = {"pit_lane_loss_s": round(self.lane_loss_s, 2)}
        if self.fuel_ratio is not None:          # the pit menu as the game's web API reports it
            extra.update(fuel_ratio_set=self.fuel_ratio, fuel_ratio_max=1.2,
                         energy_target_set_pct=self.energy_target, pit_menu_fuel_item=False)
        if self.team:                            # the pit menu's DRIVER item, as the game's web API lists it
            extra.update(team_drivers=list(self.team), driver_name=p.driver)
        return Snapshot(
            elapsed_s=self.t, time_left_s=max(0.0, self.duration - self.t), flag=flag,
            yellow_sectors=yellow, cars=cars, player_id=p.id, fuel_l=p.fuel,
            fuel_capacity_l=p.tank, energy_pct=p.energy, track_name=self.track.name,
            track_length_m=self.track.length, finished=self.finished,
            tyre_tread_pct=list(p.tread), tyre_compound="Medium",
            extra=extra)

    def track_outline(self) -> list[list[float]]:
        return self.track.outline()
