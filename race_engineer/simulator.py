"""A simulated multiclass race that stands in for Le Mans Ultimate.

It produces the same Snapshot the real reader will, including cars that stop
on track (incidents), pit stops, fuel burn and virtual energy for the player.
All drivers and the circuit are made up.
"""
from __future__ import annotations

import random
import time

from .model import CarSnap, Snapshot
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
    def __init__(self, race_minutes: float = 120.0, speed: float = 1.0, seed: int | None = None):
        self.rnd = random.Random(seed)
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
        self.orders: dict | None = None          # the driver's locked plan, see follow()
        # Stagger the grid behind the line so cars do not start on top of each other.
        numbers = self.rnd.sample([n for n in range(2, 99) if n != 94], len(self.cars))
        for i, car in enumerate(self.cars):
            car.frac = 1.0 - 0.004 * (i + 1)
            car.laps = -1
            if not car.is_player:
                car.number = str(numbers[i])
        self._wall = time.monotonic()

    # -- stepping ---------------------------------------------------------
    def poll(self) -> Snapshot:
        now = time.monotonic()
        self.step((now - self._wall) * self.speed)
        self._wall = now
        return self.snapshot()

    def follow(self, orders: dict | None) -> None:
        """Make the simulated driver obey the locked plan: when to pit, what to take, burn target."""
        self.orders = orders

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
            if take:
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
            car.wants_pit = False
        orders = self.orders if car.is_player else None
        k = 1.0                                   # share of normal burn while saving to a target
        if orders and orders.get("fuel_target"):
            k = min(1.0, orders["fuel_target"] / car.burn)
        v = self.track.speed_factor(car.frac) * self.track.t0 / (car.lap_target + (1.0 - k) * 100.0 * 0.09)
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
                car.stopped_until = cross + self.rnd.uniform(28.0, 42.0)
                car.pit_release = True
                car.pit_stops += 1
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
                last_sectors=c.last_sectors, pit_stops=c.pit_stops, lap_start_s=c.lap_start))
        flag = "finish" if self.finished else ("yellow" if any(yellow) else "green")
        p = self.player
        return Snapshot(
            elapsed_s=self.t, time_left_s=max(0.0, self.duration - self.t), flag=flag,
            yellow_sectors=yellow, cars=cars, player_id=p.id, fuel_l=p.fuel,
            fuel_capacity_l=p.tank, energy_pct=p.energy, track_name=self.track.name,
            track_length_m=self.track.length, finished=self.finished,
            tyre_tread_pct=list(p.tread), tyre_compound="Medium",
            extra={"sector_ends": list(SECTOR_ENDS[:2])})

    def track_outline(self) -> list[list[float]]:
        return self.track.outline()
