"""The race plan with its stops at given laps (plans.fixed_plan).

build_plans places the stops itself and sizes every fill for the rest of the race. A race plan
the driver picked before the start fixes the laps instead, and each stop takes only what the stint
to the next planned stop needs (the last one what the finish needs), with the same reserves, the
same fuel ratio and the same time stopped as every other plan.

The owner's example runs through these tests: a race of 94 laps in a car whose full load does 30
laps, stopped at laps 30, 60 and 90 (long first), at 4, 34 and 64 (short first) and at 24, 47 and
71 (even).
"""
import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import team as teammod  # noqa: E402
from race_engineer.plans import (RESERVE_LAPS, Assumptions, build_plans, fixed_plan, follow_plan,  # noqa: E402
                                 stint_ratio)

MARGIN = 0.5                # build_plans' own margin_laps
FINISH = 1.0                # Assumptions.finish_margin_laps

# Three cars at the start of the 94 laps, each on a full load of 30.58 laps (the end of lap 30 is
# reached with the reserve in hand, the end of lap 31 is not):
# a car filled in litres, 3.27 L a lap from a 100 L tank;
LITRES = dict(current_lap=1, lap_frac=0.0, laps_to_finish=94.0, fuel_l=100.0, fuel_per_lap=3.27, capacity_l=100.0)
# a car with virtual energy, 3.27% a lap, and fuel to spare (its pit menu has a fuel item);
ENERGY = dict(current_lap=1, lap_frac=0.0, laps_to_finish=94.0, fuel_l=110.0, fuel_per_lap=2.9, capacity_l=110.0,
              energy_pct=100.0, energy_per_lap=3.27)
# and the same car with a fuel ratio in its pit menu, started on 100% x 0.90 = 90 L.
RATIO = dict(ENERGY, fuel_l=90.0, fuel_ratio_lap=0.89)
CARS = {"litres": LITRES, "energy": ENERGY, "ratio": RATIO}

LONG_FIRST, SHORT_FIRST, EVEN = [30, 60, 90], [4, 34, 64], [24, 47, 71]


def col(plan, key):
    return [s[key] for s in plan["stops"]]


def in_hand(race, plan):
    """What the plan's own figures leave in the car: the laps in hand (on whichever runs out first,
    fuel or energy) on reaching each stop, and at the finish."""
    fpl, epl = race["fuel_per_lap"], race.get("energy_per_lap")
    fuel, energy, to_go, out = race["fuel_l"], race.get("energy_pct"), race["laps_to_finish"], []

    def laps():
        return fuel / fpl if epl is None else min(fuel / fpl, energy / epl)

    for s in plan["stops"]:
        fuel -= s["in_laps"] * fpl
        to_go -= s["in_laps"]
        if epl is not None:
            energy -= s["in_laps"] * epl
        out.append(laps())
        fuel += s["add_l"]
        if epl is not None:
            energy = s["energy_to_pct"]
    return out, laps() - to_go


def drive(race, laps, at=0.9):
    """The race driven as the plan says, for a car with a fuel item in its pit menu: at each stop
    the driver puts in the litres the stop shows (to 0.1 L) and sets the energy it shows (a whole
    percent), and `at` of the way round every in-lap the plan is worked again from what is in the
    car. The plan of each in-lap, in order; None, and no further, where the plan is refused."""
    fpl, epl = race["fuel_per_lap"], race.get("energy_per_lap")
    now, out = dict(race), []
    for i, lap in enumerate(laps):
        run = lap - now["current_lap"] + at - now["lap_frac"]
        now.update(current_lap=lap, lap_frac=at, laps_to_finish=now["laps_to_finish"] - run,
                   fuel_l=now["fuel_l"] - run * fpl)
        if epl is not None:
            now["energy_pct"] -= run * epl
        plan = fixed_plan(stop_laps=laps[i:], **now)
        out.append(plan)
        if plan is None:
            break
        stop, rest = plan["stops"][0], 1.0 - at
        now.update(current_lap=lap + 1, lap_frac=0.0, laps_to_finish=now["laps_to_finish"] - rest,
                   fuel_l=now["fuel_l"] - rest * fpl + stop["add_l"])
        if epl is not None:
            now["energy_pct"] = float(stop["energy_to_pct"])
    return out


class FillTests(unittest.TestCase):
    def test_a_litres_car_takes_the_fuel_for_the_stint_to_the_next_stop(self):
        plan = fixed_plan(stop_laps=EVEN, **LITRES)
        self.assertEqual(col(plan, "lap"), EVEN)
        # Lap 24: 100 - 24 x 3.27 = 21.52 L in the car. The next stop is 23 laps on: with the margin
        # and the reserve, 23.65 laps = 77.34 L, so 55.82 L is wanted: 55.9 L, the next 0.1 L up.
        # Lap 47: 2.21 L is left (77.42 less 23 laps), and 24 laps to lap 71 want 80.61 L: 78.4 L.
        self.assertEqual(col(plan, "add_l")[:2], [55.9, 78.4])
        over = plan["stops"][0]["add_l"] - ((23 + MARGIN + RESERVE_LAPS) * 3.27 - (100 - 24 * 3.27))
        self.assertTrue(0.0 <= over < 0.1, over)
        # The walk the other plans use sizes that first fill for the rest of the race: a full tank.
        full = follow_plan(stop_lap=24, **LITRES)["stops"][0]
        self.assertEqual(full["add_l"], 78.5)
        self.assertLess(plan["stops"][0]["add_l"], full["add_l"] - 20)
        self.assertEqual(col(plan, "energy_to_pct"), [None] * 3)
        self.assertEqual(col(plan, "fuel_ratio"), [None] * 3)

    def test_an_energy_car_takes_the_energy_and_the_fuel_for_the_stint_to_the_next_stop(self):
        plan = fixed_plan(stop_laps=EVEN, **ENERGY)
        # 23.65 laps x 3.27% = 77.3%, then 24.65 laps = 80.6%: the whole percent above each.
        self.assertEqual(col(plan, "energy_to_pct")[:2], [78, 81])
        # The litres the same way, and the reserve more than the energy: 23.8 laps x 2.9 = 69.02 L wanted
        # with 110 - 24 x 2.9 = 40.4 L in the car, so 28.62 L: 28.7 L. Then 2.4 L is left, and 24.8
        # laps want 71.92 L: 69.52 L is 69.6 L.
        self.assertEqual(col(plan, "add_l")[:2], [28.7, 69.6])
        self.assertEqual(col(plan, "fuel_ratio"), [None] * 3)
        self.assertEqual(follow_plan(stop_lap=24, **ENERGY)["stops"][0]["energy_to_pct"], 100)   # the other walk

    def test_a_ratio_car_takes_the_energy_for_the_stint_and_the_ratio_that_goes_with_it(self):
        plan = fixed_plan(stop_laps=EVEN, **RATIO)
        self.assertEqual(col(plan, "energy_to_pct")[:2], [78, 81])
        for stop in plan["stops"]:
            # The ratio is stint_ratio's for that energy target, and the tank is filled to target x ratio.
            ratio = stint_ratio(energy_to_pct=stop["energy_to_pct"], fuel_per_lap=2.9, energy_per_lap=3.27,
                                lap_ratio=0.89, capacity_l=110.0)[0]
            self.assertEqual(stop["fuel_ratio"], ratio)
            self.assertAlmostEqual(stop["fuel_after_l"], stop["energy_to_pct"] * ratio, delta=0.051)
        self.assertEqual(col(plan, "fuel_ratio"), [0.9, 0.9, 0.9])
        self.assertEqual(col(plan, "fuel_after_l"), [70.2, 72.9, 72.0])
        # 90 - 24 x 2.9 = 20.4 L in the car at lap 24, filled to 70.2: 49.8 L. Then 70.2 - 23 x 2.9 = 3.5 L, to 72.9.
        self.assertEqual(col(plan, "add_l")[:2], [49.8, 69.4])

    def test_every_stop_is_reached_with_the_reserve_and_not_with_a_load_for_the_rest_of_the_race(self):
        for car, race in CARS.items():
            for laps in (LONG_FIRST, SHORT_FIRST, EVEN, [20, 30, 55, 75]):
                with self.subTest(car=car, laps=laps):
                    plan = fixed_plan(stop_laps=laps, **race)
                    self.assertEqual(col(plan, "lap"), laps)
                    at_stops, at_finish = in_hand(race, plan)
                    for left in at_stops:
                        self.assertGreaterEqual(left, RESERVE_LAPS)
                    # After a fill: the reserve and the margin, and at most a third of a lap more (the
                    # energy is the next whole percent up, 0.31 of a lap at most, and the ratio's
                    # 0.01 steps round a little up).
                    for left in at_stops[1:]:
                        self.assertLessEqual(left, RESERVE_LAPS + MARGIN + 0.35)
                    self.assertGreaterEqual(at_finish, MARGIN - 0.2)
                    self.assertLessEqual(at_finish, MARGIN + FINISH + 0.2)

    def test_the_last_stop_fills_for_the_finish(self):
        # Lap 71, 23 laps to go: with the margin and the lap a timed race can add, 24.5 laps.
        plan = fixed_plan(stop_laps=EVEN, **LITRES)
        self.assertEqual(plan["stops"][-1]["add_l"], 78.0)              # 24.5 x 3.27 = 80.12 L, less the 2.13 L left
        self.assertEqual(fixed_plan(stop_laps=EVEN, **ENERGY)["stops"][-1]["energy_to_pct"], 80)    # 24.5 x 3.27%
        # Lap 90, four laps to go: a splash for 5.5 laps, at the ratio a short stint needs.
        last = fixed_plan(stop_laps=LONG_FIRST, **RATIO)["stops"][-1]
        self.assertEqual((last["energy_to_pct"], last["fuel_ratio"], last["fuel_after_l"]), (18, 0.92, 16.6))

    def test_a_plan_with_one_stop_left_is_the_same_sums_as_a_stop_locked_at_that_lap(self):
        # The last stop of a plan fills for the finish as follow_plan does: with one stop to make,
        # the two are the same plan under another name. One figure apart: the litres of a fixed
        # plan are the next 0.1 L up, where the locked plan shows them to the nearest (and a
        # twentieth of a second of hose can show in the time).
        game = Assumptions(pit_lane_loss_s=27.0, stationary_s=2.0, refuel_l_per_s=4.0, energy_pct_per_s=2.5,
                           tyre_change_s=12.0)
        worn = dict(tyre_tread=70.0, tyre_rate=1.2, tyre_sets_left=2)
        for car, race in CARS.items():
            for more in ({}, {"assume": game}, worn, {"margin_laps": 1.5}, {"repair_s": 31.0}):
                with self.subTest(car=car, more=more):
                    # Lap 66 on nine tenths of a load: 27.5 laps in the car and 28.6 to go.
                    late = dict(race, current_lap=66, lap_frac=0.4, laps_to_finish=28.6, fuel_l=0.9 * race["fuel_l"],
                                **more)
                    if "energy_pct" in race:
                        late["energy_pct"] = 90.0
                    plan = fixed_plan(stop_laps=LONG_FIRST, **late)
                    locked = follow_plan(stop_lap=90, **late)
                    self.assertEqual(col(plan, "lap"), [90])
                    for stop, other in zip(plan["stops"], locked["stops"]):
                        del stop["energy_laps"]
                        if "fuel_ratio_lap" in race:        # a ratio car: the game fills it, nothing is rounded here
                            self.assertEqual(stop["add_l"], other["add_l"])
                        more_l = round(stop.pop("add_l") - other["add_l"], 6)
                        self.assertIn(more_l, (0.0, 0.1))
                        self.assertLessEqual(abs(stop.pop("est_stop_s") - other["est_stop_s"]), 1)
                        self.assertEqual(stop, {k: v for k, v in other.items() if k not in ("add_l", "est_stop_s")})
                    self.assertAlmostEqual(plan.pop("est_time_cost_s"), locked["est_time_cost_s"], delta=0.11)
                    rest = {k: v for k, v in locked.items() if k not in ("est_time_cost_s", "stops")}
                    self.assertEqual({k: v for k, v in dict(plan, key="locked", name="Locked plan").items() if k != "stops"},
                                     rest)

    def test_the_margin_asked_for_is_in_every_fill(self):
        half, one = (fixed_plan(stop_laps=EVEN, **LITRES, margin_laps=m)["stops"][0]["add_l"] for m in (0.5, 1.0))
        self.assertAlmostEqual(one - half, 0.5 * 3.27, delta=0.11)       # half a lap of fuel more
        self.assertEqual(fixed_plan(stop_laps=EVEN, **ENERGY, margin_laps=1.0)["stops"][0]["energy_to_pct"], 79)

    def test_the_time_stopped_is_the_longer_of_fuel_and_energy_with_the_tyres_on_top(self):
        game = Assumptions(pit_lane_loss_s=0.0, stationary_s=2.0, refuel_l_per_s=4.0, energy_pct_per_s=2.5,
                           tyre_change_s=12.0)
        kept, new = (fixed_plan(stop_laps=EVEN, new_tyres=[False, t, False], **RATIO, assume=game)["stops"][1]
                     for t in (False, True))
        # Lap 47: 69.4 L is 2 + 17.4 s of fuel; the energy, from 2.1% to 80.6%, is 31.4 s and the longer.
        self.assertEqual(kept["add_l"], 69.4)
        self.assertEqual(kept["est_stop_s"], 31)
        self.assertEqual(new["est_stop_s"], 31 + 12)
        # The usual figures: the pit lane, the hose and the fuel (55.9 L at 2.2 L a second).
        self.assertEqual(fixed_plan(stop_laps=EVEN, **LITRES)["stops"][0]["est_stop_s"], round(32.0 + 8.0 + 55.9 / 2.2))

    def test_each_stop_says_the_laps_its_energy_lasts_as_the_game_shows_them(self):
        plan = fixed_plan(stop_laps=EVEN, **RATIO)
        self.assertEqual(col(plan, "energy_laps"), [23.9, 24.8, 24.5])  # 78%, 81% and 80% at 3.27% a lap
        for stop in plan["stops"]:
            self.assertEqual(stop["energy_laps"], round(stop["energy_to_pct"] / 3.27, 1))
        self.assertEqual(col(fixed_plan(stop_laps=LONG_FIRST, **ENERGY), "energy_laps"), [30.6, 30.6, 5.5])
        # A car without virtual energy has no such laps, and the other plans do not say them at all.
        self.assertEqual(col(fixed_plan(stop_laps=EVEN, **LITRES), "energy_laps"), [None] * 3)
        for other in build_plans(**RATIO) + [follow_plan(stop_lap=24, **RATIO)]:
            self.assertTrue(other["stops"])
            self.assertTrue(all("energy_laps" not in s for s in other["stops"]))


class ShownFiguresTests(unittest.TestCase):
    """What a stop shows is what the driver sets: rounded, it must still reach the next planned stop."""

    # A car with a fuel item beside its energy: 1.98 L and 5.22% a lap, so a full load is 19.16 laps
    # and a 19-lap stint is reached with the reserve and almost nothing more.
    FULL = dict(current_lap=1, lap_frac=0.0, fuel_per_lap=1.98, capacity_l=90.0, energy_per_lap=5.22)
    # A car that uses 1.402% a lap, planned with no margin at all.
    SLOW = dict(current_lap=1, lap_frac=0.0, laps_to_finish=60.0, fuel_l=100.0, fuel_per_lap=1.0, capacity_l=100.0,
                energy_pct=60.0, energy_per_lap=1.402, margin_laps=0.0)

    def test_the_energy_shown_for_a_planned_stop_is_rounded_up_never_below_what_the_stint_needs(self):
        # Lap 28, 18 laps to the stop at lap 46: with the reserve, 18.15 x 1.402 = 25.45%. To the nearest
        # that is 25%, which runs out 0.17 of a lap before the stop: the stop says 26%.
        for more in ({}, {"fuel_ratio_lap": 0.72}):
            with self.subTest(more=more):
                plan = fixed_plan(stop_laps=[10, 28, 46], **self.SLOW, **more)
                self.assertEqual(plan["stops"][1]["energy_to_pct"], 26)
                self.assertEqual(plan["stops"][1]["energy_laps"], 18.5)         # 26 / 1.402, as the game shows it
                self.assertGreaterEqual(26 - 18 * 1.402, RESERVE_LAPS * 1.402)
        # Driven as shown, every in-lap still has its plan.
        driven = drive(self.SLOW, [10, 28, 46])
        self.assertEqual([p and col(p, "lap")[0] for p in driven], [10, 28, 46])
        # With the margin too: 18.65 x 1.402 = 26.15% is 27%, not 26.
        self.assertEqual(fixed_plan(stop_laps=[10, 28, 46], **dict(self.SLOW, margin_laps=0.5))["stops"][1]
                         ["energy_to_pct"], 27)

    def test_no_stop_shows_less_energy_than_the_stint_to_the_next_planned_stop_needs(self):
        for car, race in (("energy", ENERGY), ("ratio", RATIO)):
            for laps in (EVEN, SHORT_FIRST, [20, 30, 55, 75], [7, 19, 33, 48, 60, 77]):
                for margin in (0.0, 0.25, 0.5):
                    with self.subTest(car=car, laps=laps, margin=margin):
                        plan = fixed_plan(stop_laps=laps, **race, margin_laps=margin)
                        for i, (stop, nxt) in enumerate(zip(plan["stops"], laps[1:])):
                            need = min(100.0, (nxt - stop["lap"] + RESERVE_LAPS + margin) * 3.27)
                            self.assertGreaterEqual(stop["energy_to_pct"], need - 1e-9)
                            if i:       # and no more than the whole percent above it (the first stop
                                self.assertLess(stop["energy_to_pct"], need + 1.0)    # may come with more in the car)

    def test_the_last_stop_shows_the_energy_to_the_nearest_percent_as_the_other_plans_do(self):
        # Lap 71, 23 laps to go: 24.5 laps x 3.27 = 80.1% is 80% (the lap a timed race can add is in it:
        # nothing is short), where a stop with a planned stop after it would say 81%.
        self.assertEqual(col(fixed_plan(stop_laps=EVEN, **ENERGY), "energy_to_pct"), [78, 81, 80])
        late = dict(ENERGY, current_lap=66, lap_frac=0.4, laps_to_finish=28.6, fuel_l=99.0, energy_pct=90.0,
                    margin_laps=1.5)
        self.assertEqual(col(fixed_plan(stop_laps=LONG_FIRST, **late), "energy_to_pct"), [21])     # 6.5 x 3.27 = 21.3%
        self.assertEqual(col(follow_plan(stop_lap=90, **late), "energy_to_pct"), [21])

    def test_a_car_with_a_fuel_item_takes_fuel_for_the_reserve_longer_than_its_energy_lasts(self):
        # A full load of energy is 19.157 laps. The fuel beside it is for 19.307 laps (38.23 L), as a
        # fuel ratio would give: 0.38 L is left at the end of lap 19, so 37.85 L is wanted and 37.9 L
        # goes in (37.6 L would be the fuel for the energy's own laps, a whisker short).
        race = dict(self.FULL, laps_to_finish=110.0, fuel_l=38.0, energy_pct=100.0)
        plan = fixed_plan(stop_laps=[19, 38, 57, 76, 95], **race)
        self.assertEqual(col(plan, "energy_to_pct")[:4], [100, 100, 100, 100])
        self.assertEqual(plan["stops"][0]["add_l"], 37.9)
        over = plan["stops"][0]["add_l"] - ((100 / 5.22 + RESERVE_LAPS) * 1.98 - (38.0 - 19 * 1.98))
        self.assertTrue(0.0 <= over < 0.1, over)
        # The last stop fills for the finish as the other plans do: 15 laps, the margin and a lap.
        last = dict(race, current_lap=95, lap_frac=0.5, laps_to_finish=15.5, fuel_l=2.0, energy_pct=5.0)
        self.assertEqual(col(fixed_plan(stop_laps=[95], **last), "add_l"), col(follow_plan(stop_lap=95, **last), "add_l"))
        # Never more than the tank holds: 37.72 L of room is 37.7 L, the last 0.1 L that fits.
        small = fixed_plan(stop_laps=[19, 38, 57, 76, 95], **dict(race, capacity_l=38.1))
        self.assertEqual(small["stops"][0]["add_l"], 37.7)
        self.assertLessEqual(0.38 + small["stops"][0]["add_l"], 38.1)

    def test_the_litres_as_they_are_shown_always_reach_the_next_planned_stop(self):
        # 120 laps after two formation laps on a load for the first stint: 19-lap stints, each on a
        # full load of energy. Driven as shown, every in-lap still has its plan at the planned laps.
        laps = [17, 36, 55, 74, 93, 112]
        race = dict(self.FULL, laps_to_finish=120.0, fuel_l=34.04, energy_pct=89.56)
        driven = drive(race, laps)
        self.assertEqual([p and col(p, "lap") for p in driven], [laps[i:] for i in range(6)])
        # So does a car filled in litres only, and a longer race.
        self.assertNotIn(None, drive(LITRES, EVEN))
        self.assertNotIn(None, drive(dict(race, laps_to_finish=356.0), list(range(17, 341, 19))))


def drive_as_shown(race, laps, ats=(0.0, 0.5, 0.9)):
    """The race driven as the plan says by a driver who sets the car as each stop shows: the litres
    it shows (0.1 L steps) and the energy it shows (a whole percent). The plan is worked again at
    each of `ats` of the way round every in-lap, and again on the first yard after every stop.
    Returns [(where, the plan or None)]: a None is the plan refusing itself. Stops at the first."""
    fpl, epl, cap = race["fuel_per_lap"], race.get("energy_per_lap"), race["capacity_l"]
    now, out = dict(race), []

    def move(lap, frac):
        run = lap - now["current_lap"] + frac - now["lap_frac"]
        now.update(current_lap=lap, lap_frac=frac, laps_to_finish=now["laps_to_finish"] - run,
                   fuel_l=now["fuel_l"] - run * fpl)
        if epl is not None:
            now["energy_pct"] -= run * epl

    for i, lap in enumerate(laps):
        plan = None
        for at in ats:
            move(lap, at)
            plan = fixed_plan(stop_laps=laps[i:], **now)
            out.append((f"lap {lap} at {at}", plan))
            if plan is None:
                return out
        stop = plan["stops"][0]
        move(lap + 1, 0.0)
        now["fuel_l"] += stop["add_l"]
        if now["fuel_l"] > cap + 1e-9:
            out.append((f"lap {lap}: {stop['add_l']} L is more than the tank holds", None))
            return out
        if epl is not None:
            now["energy_pct"] = max(now["energy_pct"], float(stop["energy_to_pct"]))
        out.append((f"after the stop on lap {lap}", fixed_plan(stop_laps=laps[i + 1:], **now)))
        if out[-1][1] is None:
            return out
    return out


class DrivenAsShownTests(unittest.TestCase):
    """The litres a stop shows are the litres the driver sets, 0.1 L at a time: the next 0.1 L up,
    never more than the tank has room for, and the plan goes on with exactly those litres. So a
    car set as each stop shows is never refused its own plan."""

    @staticmethod
    def edge_race(rng, energy, margin):
        """A random car and a plan with every stint as long as a full load allows (the stints a
        rounded figure knocks over): (the race from its start load, the stop laps)."""
        fpl, cap = round(rng.uniform(1.5, 5.0), 2), float(rng.choice([45, 60, 75, 90, 100, 110, 120]))
        epl = round(rng.uniform(1.5, 6.0), 2) if energy else None
        full = cap / fpl if epl is None else min(cap / fpl, 100.0 / epl)
        most = math.floor(full - RESERVE_LAPS + 1e-9)
        if most < 3:
            return None
        stints = [rng.randint(1, most)] + [most - rng.choice([0, 0, 0, 1, 3]) for _ in range(rng.randint(1, 5))]
        stints.append(rng.randint(2, max(2, math.floor(full - margin + 1e-9))))
        laps, at = [], 0
        for n in stints[:-1]:
            at += n
            laps.append(at)
        # The load the car starts on: the first stint with the reserves, set as the garage takes it.
        first = stints[0] + margin + RESERVE_LAPS
        race = dict(current_lap=1, lap_frac=0.0, laps_to_finish=float(sum(stints)), fuel_per_lap=fpl, capacity_l=cap,
                    fuel_l=min(cap, math.ceil(first * fpl * 10.0) / 10.0), margin_laps=margin)
        if epl is not None:
            race.update(energy_per_lap=epl, energy_pct=float(min(100, math.ceil(first * epl))),
                        fuel_l=min(cap, math.ceil((first + RESERVE_LAPS) * fpl * 10.0) / 10.0))
        return race, laps

    def test_the_litres_of_every_stop_are_the_next_tenth_up_and_never_more_than_the_tank_holds(self):
        # 100 L tank, 3.27 L a lap, stops at laps 24, 47 and 71 (see FillTests for the sums).
        plan = fixed_plan(stop_laps=EVEN, **LITRES)
        self.assertEqual(col(plan, "add_l"), [55.9, 78.4, 78.0])        # 55.82 L wanted, 78.40, and 77.99 for the finish
        # The last stop too. Lap 90 on a full tank at lap 60: 1.9 L left, 5.5 laps want 17.985 L,
        # so 16.085 L is wanted: 16.1 L (and the same here to the nearest). A quarter of a lap more
        # margin: 16.9025 L is wanted, and it is 17.0 L, not the 16.9 L that would be a whisker short.
        self.assertEqual(fixed_plan(stop_laps=LONG_FIRST, **LITRES)["stops"][-1]["add_l"], 16.1)
        self.assertEqual(fixed_plan(stop_laps=LONG_FIRST, **LITRES, margin_laps=0.75)["stops"][-1]["add_l"], 17.0)
        # A fill the tank cuts short is the last 0.1 L that fits, never one that does not: after
        # four laps there is room for 13.08 L, and 13.0 L goes in.
        self.assertEqual(fixed_plan(stop_laps=SHORT_FIRST, **LITRES)["stops"][0]["add_l"], 13.0)
        # A fill that is a whole 0.1 L already is not a step more: 20 laps at 3.0 L from 90 L leave
        # 30 L, and 20.65 laps to the next stop want 61.95 L: 31.95 L is 32.0 L; with 0.05 L more
        # in the car it is 31.9 L exactly.
        whole = dict(current_lap=1, lap_frac=0.0, laps_to_finish=60.0, fuel_l=90.0, fuel_per_lap=3.0, capacity_l=90.0)
        self.assertEqual(fixed_plan(stop_laps=[20, 40], **whole)["stops"][0]["add_l"], 32.0)
        self.assertEqual(fixed_plan(stop_laps=[20, 40], **dict(whole, fuel_l=90.05, capacity_l=95.0))["stops"][0]["add_l"],
                         31.9)

    def test_the_plan_goes_on_with_the_litres_it_shows(self):
        # What the next stop finds in the car is what this one showed, to the last 0.01 L: lap 24
        # leaves 21.52 L, 55.9 L goes in, 23 laps burn 75.21 L, so 2.21 L is left at lap 47 and the
        # 80.61 L wanted there is 78.4 L more. (Counted on 55.82 L it would be 78.5 L.)
        plan = fixed_plan(stop_laps=EVEN, **LITRES)
        left = 100.0 - 24 * 3.27 + plan["stops"][0]["add_l"] - 23 * 3.27
        self.assertAlmostEqual(left, 2.21, places=6)
        self.assertEqual(plan["stops"][1]["add_l"], round(math.ceil(((24 + MARGIN + RESERVE_LAPS) * 3.27 - left) * 10) / 10, 1))
        # The time stopped is for the litres shown too: 8 s of hose and 55.9 L at 2.2 L a second.
        self.assertEqual(plan["stops"][0]["est_stop_s"], round(32.0 + 8.0 + 55.9 / 2.2))

    def test_a_car_with_a_fuel_ratio_is_filled_by_the_game_and_nothing_of_it_is_rounded_up(self):
        # Target x ratio is what the game puts in the tank: the litres are as the other plans give them.
        late = dict(RATIO, current_lap=66, lap_frac=0.4, laps_to_finish=28.6, fuel_l=81.37, energy_pct=90.0)
        plan, locked = fixed_plan(stop_laps=LONG_FIRST, **late), follow_plan(stop_lap=90, **late)
        self.assertEqual(col(plan, "add_l"), col(locked, "add_l"))
        self.assertEqual(col(plan, "fuel_after_l"), col(locked, "fuel_after_l"))

    def test_the_owners_cars_driven_as_shown_are_never_refused_their_own_plan(self):
        for car, race in (("litres", LITRES), ("energy", ENERGY)):
            for laps in (LONG_FIRST, SHORT_FIRST, EVEN, [20, 30, 55, 75]):
                for margin in (0.5, 0.25, 0.0):
                    with self.subTest(car=car, laps=laps, margin=margin):
                        driven = drive_as_shown(dict(race, margin_laps=margin), laps)
                        self.assertEqual([where for where, plan in driven if plan is None], [])
                        self.assertEqual(len(driven), 4 * len(laps))

    def test_a_stint_the_litres_as_set_do_not_reach_is_refused_before_the_race_and_not_after_the_stop(self):
        # 1.95 L a lap from a 90 L tank is 46.154 laps: 46 laps are reached with the reserve and
        # 0.004 of a lap more, on a tank full to the brim. Started on 35.5 L, the stop on lap 17 has
        # room for 87.65 L: 87.6 L is the most that can be set, the car leaves on 89.95 L, and that
        # is 0.02 of a lap short of the 46 laps after it. The plan says so at once (it used to count
        # on a full tank, show 87.6 or 87.7 L, and refuse itself on the lap after the stop).
        race = dict(current_lap=1, lap_frac=0.0, laps_to_finish=246.0, fuel_l=35.5, fuel_per_lap=1.95, capacity_l=90.0)
        laps = [17, 63, 109, 155, 201]
        self.assertIsNone(fixed_plan(stop_laps=laps, **race))
        # Started on 35.55 L there is room for 87.6 L exactly: the tank is full, the 46 laps are
        # reached, and driven as shown the plan holds at every stop.
        driven = drive_as_shown(dict(race, fuel_l=35.55), laps)
        self.assertEqual([where for where, plan in driven if plan is None], [])
        self.assertEqual(len(driven), 20)

    def test_random_cars_on_full_stints_driven_as_shown_are_never_refused_their_own_plan(self):
        rng = random.Random(20261220)
        for energy in (False, True):
            for margin in (0.5, 0.0):
                driven_n, tries = 0, 0
                while driven_n < 150 and tries < 2000:           # (bounded: a failing step cannot hang)
                    tries += 1
                    made = self.edge_race(rng, energy, margin)
                    if made is None or fixed_plan(stop_laps=made[1], **made[0]) is None:
                        continue                                 # not a plan to begin with: nothing to drive
                    race, laps = made
                    driven_n += 1
                    driven = drive_as_shown(race, laps)
                    refused = [where for where, plan in driven if plan is None]
                    self.assertEqual(refused, [], (energy, margin, race, laps))
                    self.assertEqual(len(driven), 4 * len(laps))
                self.assertEqual(driven_n, 150, (energy, margin, tries))


class OwnersExampleTests(unittest.TestCase):
    """94 laps on a 30-lap load, three ways."""

    def plans(self, laps):
        out = []
        for car, race in CARS.items():
            plan = fixed_plan(stop_laps=laps, **race)
            self.assertIsNotNone(plan, car)
            self.assertEqual((col(plan, "lap"), plan["stop_count"]), (laps, 3), car)
            out.append((car, plan))
        return out

    def test_long_first_is_three_full_stints_and_four_laps(self):
        for car, plan in self.plans(LONG_FIRST):
            self.assertEqual(col(plan, "in_laps"), [30.0, 30.0, 30.0])
            if car == "litres":
                self.assertEqual(col(plan, "add_l"), [98.1, 98.1, 16.1])        # a full tank twice, then a splash
            else:
                self.assertEqual(col(plan, "energy_to_pct"), [100, 100, 18])
                self.assertEqual(col(plan, "energy_laps"), [30.6, 30.6, 5.5])
            if car == "ratio":
                self.assertEqual(col(plan, "fuel_after_l"), [90.0, 90.0, 16.6])

    def test_short_first_is_four_laps_and_three_full_stints(self):
        for car, plan in self.plans(SHORT_FIRST):
            self.assertEqual(col(plan, "in_laps"), [4.0, 30.0, 30.0])
            if car == "litres":
                # Back to full after four laps: 13.08 L of room is 13.0 L, the last 0.1 L that fits.
                self.assertEqual(col(plan, "add_l"), [13.0, 98.1, 98.1])
            else:
                self.assertEqual(col(plan, "energy_to_pct"), [100, 100, 100])
                self.assertEqual(col(plan, "energy_laps"), [30.6, 30.6, 30.6])
            if car == "ratio":
                self.assertEqual(col(plan, "fuel_after_l"), [90.0, 90.0, 90.0])

    def test_even_is_four_stints_of_23_or_24_laps_and_no_full_load(self):
        for car, plan in self.plans(EVEN):
            self.assertEqual(col(plan, "in_laps"), [24.0, 23.0, 24.0])
            if car == "litres":
                self.assertEqual(col(plan, "add_l"), [55.9, 78.4, 78.0])
            else:
                self.assertEqual(col(plan, "energy_to_pct"), [78, 81, 80])
                self.assertEqual(col(plan, "energy_laps"), [23.9, 24.8, 24.5])
            if car == "ratio":
                self.assertEqual(col(plan, "fuel_after_l"), [70.2, 72.9, 72.0])

    def test_a_30_lap_load_does_not_do_31_laps_nor_the_race_on_two_stops(self):
        for car, race in CARS.items():
            with self.subTest(car=car):
                self.assertIsNone(fixed_plan(stop_laps=[31, 61, 91], **race))
                self.assertIsNone(fixed_plan(stop_laps=[30, 60], **race))


class TyreTests(unittest.TestCase):
    # 1% a lap from new: a set is at the 25% wear limit after 75 laps.
    WEAR = dict(LITRES, tyre_tread=100.0, tyre_rate=1.0)

    def test_each_stop_fits_new_tyres_or_keeps_them_as_the_plan_says(self):
        plan = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[True, False, True], **self.WEAR)
        self.assertEqual(col(plan, "new_tyres"), [True, False, True])
        self.assertEqual((plan["tyre_sets_used"], plan["tyre_risk"]), (2, False))
        self.assertEqual((plan["min_tread_pct"], plan["end_tread_pct"]), (40.0, 96.0))   # 60 laps on the second set
        # Left to itself the walk changes at laps 30 and 60 (see the next test): the plan's word is kept instead.
        plan = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[False, False, False], **self.WEAR)
        self.assertEqual(col(plan, "new_tyres"), [False, False, False])
        # One set for 94 laps ends on 6%: the plan is as asked, and says the tyres go past the limit.
        self.assertEqual((plan["tyre_sets_used"], plan["tyre_risk"], plan["end_tread_pct"]), (0, True, 6.0))

    def test_none_leaves_a_stop_to_the_tyre_rules(self):
        rules = [True, True, False]             # build_plans' own choice for these stops
        self.assertEqual(col(build_plans(**self.WEAR)[0], "new_tyres"), rules)
        for choice in (None, [None, None, None], [], [None]):
            self.assertEqual(col(fixed_plan(stop_laps=LONG_FIRST, new_tyres=choice, **self.WEAR), "new_tyres"), rules)
        # Kept at lap 30, the set is on 40% at lap 60 and would be on 10% at lap 90: the rules change it.
        plan = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[False, None, None], **self.WEAR)
        self.assertEqual(col(plan, "new_tyres"), [False, True, False])
        self.assertFalse(plan["tyre_risk"])
        # A list shorter than the stops: the rest are None.
        self.assertEqual(col(fixed_plan(stop_laps=LONG_FIRST, new_tyres=[False], **self.WEAR), "new_tyres"),
                         [False, True, False])

    def test_without_tread_figures_the_plans_choice_still_counts(self):
        plan = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[True, False, None], **LITRES)
        self.assertEqual(col(plan, "new_tyres"), [True, False, None])
        self.assertEqual((plan["tyre_sets_used"], plan["tyre_risk"]), (1, None))
        plain = fixed_plan(stop_laps=LONG_FIRST, **LITRES)
        self.assertEqual(col(plain, "new_tyres"), [None, None, None])
        self.assertEqual(plan["stops"][0]["est_stop_s"], plain["stops"][0]["est_stop_s"] + 18)   # the tyre change

    def test_new_tyres_cost_the_tyre_change_time(self):
        kept, new = (fixed_plan(stop_laps=LONG_FIRST, new_tyres=[t, False, False], **self.WEAR) for t in (False, True))
        self.assertEqual(new["stops"][0]["est_stop_s"], kept["stops"][0]["est_stop_s"] + 18)
        self.assertAlmostEqual(new["est_time_cost_s"], kept["est_time_cost_s"] + 18.0, 1)

    def test_a_set_that_is_not_there_is_not_fitted(self):
        plan = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[True, True, True], **self.WEAR, tyre_sets_left=1)
        self.assertEqual(col(plan, "new_tyres"), [True, False, False])
        self.assertEqual(plan["tyre_sets_used"], 1)
        none = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[True, True, True], **LITRES, tyre_sets_left=0)
        self.assertEqual(col(none, "new_tyres"), [False, False, False])

    def test_the_tyres_do_not_move_the_fills(self):
        with_, without = (fixed_plan(stop_laps=EVEN, new_tyres=[t] * 3, **self.WEAR) for t in (True, False))
        self.assertEqual(col(with_, "add_l"), col(without, "add_l"))

    def test_a_change_of_tyre_kind_takes_new_tyres_whatever_the_plan_says(self):
        # The crossover says the other kind of tyre is quicker: the first stop fits it, though the
        # plan kept its tyres there. The later stops are the plan's own.
        wet = {"to": "wet", "name": "Wet", "gain_s_per_lap": 2.0, "horizon_laps": None, "sets_left": None,
               "tyre_rate": None, "box": False}
        for car, race in (("tread known", self.WEAR), ("no tread figures", LITRES)):
            with self.subTest(car=car):
                kept = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[False, False, False], **race)
                plan = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[False, False, False], **race, change=wet)
                self.assertEqual(col(kept, "new_tyres"), [False, False, False])
                self.assertEqual(col(plan, "new_tyres"), [True, False, False])
                self.assertEqual(col(plan, "compound_change"), [True, False, False])
                self.assertEqual(col(plan, "compound"), ["wet", "wet", "wet"])
                self.assertEqual(plan["stops"][0]["est_stop_s"], kept["stops"][0]["est_stop_s"] + 18)   # the tyre change
                self.assertEqual(col(plan, "lap"), LONG_FIRST)
                # With no set of that kind left nothing is changed, and the plan's word stands.
                none = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[False] * 3, **race, change=dict(wet, sets_left=0))
                self.assertEqual((col(none, "new_tyres"), none["change_blocked"]), ([False, False, False], True))

    def test_a_stop_for_some_corners_says_them_and_counts_them_four_to_a_set(self):
        # A saved plan's "Front Mediums. Keep Rears.": the stop says the corners (pitcalls words them).
        plan = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[("FL", "FR"), False, ["RR", "RL"]], **self.WEAR)
        self.assertEqual(col(plan, "new_tyres"), [True, False, True])
        self.assertEqual(plan["stops"][0]["corners"], ["FL", "FR"])
        self.assertNotIn("corners", plan["stops"][1])
        self.assertEqual(plan["stops"][2]["corners"], ["RL", "RR"])        # (FL FR RL RR order)
        self.assertEqual(plan["tyre_sets_used"], 1)                         # four new tyres: one set
        # The tyre change time, as for four.
        kept = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[False, False, False], **self.WEAR)
        self.assertEqual(plan["stops"][0]["est_stop_s"], kept["stops"][0]["est_stop_s"] + 18)
        # Half a set each: with one set left, two part stops fit and a new set after them does not.
        one = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[("FL", "FR"), ("RL", "RR"), True], **self.WEAR,
                         tyre_sets_left=1)
        self.assertEqual(col(one, "new_tyres"), [True, True, False])
        # (No tread figures: the same count.) One tyre is a quarter of a set: a new set does not fit after it.
        bare = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[("FL",), True, True], **LITRES, tyre_sets_left=1)
        self.assertEqual(col(bare, "new_tyres"), [True, False, False])
        self.assertEqual(bare["stops"][0]["corners"], ["FL"])

    def test_all_four_or_none_written_as_corners_and_a_change_not_in_the_wording(self):
        plan = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[["FL", "FR", "RL", "RR"], [], ("FL", "RR")], **self.WEAR)
        self.assertEqual(col(plan, "new_tyres"), [True, False, False])     # (a diagonal: left to the tyre rules)
        self.assertFalse([s for s in plan["stops"] if "corners" in s])

    def test_each_wheel_is_followed_through_a_stop_for_some_corners(self):
        # The fronts wear twice as fast as the rears. The rears only changed at lap 30: the front left
        # is the wheel that goes on wearing, and is on 6% at the flag (past the limit).
        wheels = {"corner_tread": [100.0] * 4, "corner_rates": [1.0, 0.9, 0.5, 0.4]}
        rears = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[("RL", "RR"), False, False], **self.WEAR, **wheels)
        self.assertEqual((rears["end_tread_pct"], rears["tyre_risk"]), (6.0, True))
        # The fronts changed: the front left again, on 36% at the flag.
        fronts = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[("FL", "FR"), False, False], **self.WEAR, **wheels)
        self.assertEqual((fronts["end_tread_pct"], fronts["tyre_risk"]), (36.0, False))
        # Without each wheel's figures the stop is a new set to the tread, as before.
        plain = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[("RL", "RR"), False, False], **self.WEAR)
        self.assertEqual((plain["end_tread_pct"], plain["stops"][0]["corners"]), (36.0, ["RL", "RR"]))
        # A plan with no part stop is the same plan with the wheels given or not.
        self.assertEqual(fixed_plan(stop_laps=LONG_FIRST, new_tyres=[True, False, True], **self.WEAR, **wheels),
                         fixed_plan(stop_laps=LONG_FIRST, new_tyres=[True, False, True], **self.WEAR))

    def test_a_change_of_tyre_kind_and_every_stop_after_it_is_all_four(self):
        wet = {"to": "wet", "name": "Wet", "gain_s_per_lap": 2.0, "horizon_laps": None, "sets_left": None,
               "tyre_rate": None, "box": False}
        plan = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[("FL", "FR"), ("RL", "RR"), False], **self.WEAR, change=wet)
        self.assertEqual(col(plan, "new_tyres"), [True, True, False])
        self.assertEqual(col(plan, "compound_change"), [True, False, False])
        self.assertFalse([s for s in plan["stops"] if "corners" in s])

    def test_the_tyre_rules_look_as_far_as_the_next_planned_stop_and_no_further(self):
        # Left to the rules (and the worn-tyre rule off), a set is changed when it would be below the
        # 25% limit before the next stop. At 1.59% a lap the set is on 25.3% at lap 47, the next
        # planned stop: kept at lap 24. (The fill at lap 24 lasts 0.65 of a lap past lap 47, where
        # the set would be on 24.2%: the rules do not look that far.)
        plan = fixed_plan(stop_laps=EVEN, **LITRES, tyre_tread=100.0, tyre_rate=1.59, tyre_change_pct=None)
        self.assertEqual(col(plan, "new_tyres"), [False, True, False])
        self.assertEqual((plan["tyre_risk"], plan["min_tread_pct"]), (False, 25.3))
        # At 1.6% a lap it would be on 24.8% at lap 47: changed at lap 24.
        plan = fixed_plan(stop_laps=EVEN, **LITRES, tyre_tread=100.0, tyre_rate=1.6, tyre_change_pct=None)
        self.assertEqual(col(plan, "new_tyres"), [True, True, True])


class StopsWhereThePlanHasThemTests(unittest.TestCase):
    def test_the_stops_are_at_the_planned_laps_though_the_car_would_go_further(self):
        self.assertEqual(col(build_plans(**LITRES)[0], "lap"), LONG_FIRST)       # as late as the car allows
        self.assertEqual(col(fixed_plan(stop_laps=[10, 40, 70], **LITRES), "lap"), [10, 40, 70])
        # A planned stop is made even when the fuel would last to the finish (the driver chose it).
        short = dict(LITRES, laps_to_finish=20.0)
        self.assertEqual(build_plans(**short)[0]["stop_count"], 0)
        plan = fixed_plan(stop_laps=[10], new_tyres=[True], **short)
        self.assertEqual([(s["lap"], s["add_l"], s["new_tyres"]) for s in plan["stops"]], [(10, 0.0, True)])
        # And no stop is added to a plan that has none.
        self.assertEqual(fixed_plan(stop_laps=[], **short)["stops"], [])

    def test_laps_already_behind_are_ignored(self):
        # Lap 31, the first stop made: the plan is the two stops still ahead, each with its own tyre choice.
        race = dict(LITRES, current_lap=31, lap_frac=0.2, laps_to_finish=63.8, fuel_l=99.0)
        plan = fixed_plan(stop_laps=LONG_FIRST, new_tyres=[False, True, False], **race)
        self.assertEqual([(s["lap"], s["in_laps"], s["new_tyres"]) for s in plan["stops"]],
                         [(60, 29.8, True), (90, 30.0, False)])
        self.assertEqual(plan, fixed_plan(stop_laps=[60, 90], new_tyres=[True, False], **race))
        self.assertEqual(plan, fixed_plan(stop_laps=[-3, 0, 12, 30, 60, 90], new_tyres=[1, 1, 1, True, True, False], **race))
        # The lap the car is on is not behind: its stop is still to make.
        on_it = dict(LITRES, current_lap=30, lap_frac=0.5, laps_to_finish=64.5, fuel_l=5.0)
        self.assertEqual(col(fixed_plan(stop_laps=LONG_FIRST, **on_it), "lap"), LONG_FIRST)
        # Every stop made and enough in the car: a plan with no stop, not None.
        done = dict(LITRES, current_lap=91, lap_frac=0.5, laps_to_finish=3.5, fuel_l=15.0)
        plan = fixed_plan(stop_laps=LONG_FIRST, **done)
        self.assertEqual((plan["stops"], plan["stop_count"]), ([], 0))

    def test_a_yellow_changes_nothing(self):
        # A stop this lap under a full-course yellow is cheap on the other plans. A race plan is always
        # planned green (and Le Mans Ultimate has no full-course yellow at all).
        race = dict(LITRES, current_lap=30, lap_frac=0.5, laps_to_finish=64.5, fuel_l=5.0)
        green, yellow = (follow_plan(stop_lap=30, **race, yellow=y)["stops"][0]["est_stop_s"] for y in (False, True))
        self.assertLess(yellow, green)
        plan = fixed_plan(stop_laps=LONG_FIRST, **race, yellow=True)
        self.assertEqual(plan, fixed_plan(stop_laps=LONG_FIRST, **race))
        self.assertEqual(plan, fixed_plan(stop_laps=LONG_FIRST, **race, yellow=False))
        self.assertEqual(plan["stops"][0]["est_stop_s"], green)

    def test_the_plan_has_the_keys_of_every_other_plan(self):
        plan = fixed_plan(stop_laps=LONG_FIRST, **RATIO, tyre_tread=100.0, tyre_rate=1.0, tyre_sets_left=3)
        locked = follow_plan(stop_lap=30, **RATIO, tyre_tread=100.0, tyre_rate=1.0, tyre_sets_left=3)
        self.assertEqual(set(plan), set(locked))
        for stop in plan["stops"]:
            self.assertEqual(set(stop), set(locked["stops"][0]) | {"energy_laps"})
        self.assertEqual((plan["key"], plan["name"], plan["idea"]), ("fixed", "Race plan", ""))
        named = fixed_plan(stop_laps=LONG_FIRST, key="raceplan", name="Long first", idea="Full stints first.", **RATIO)
        self.assertEqual((named["key"], named["name"], named["idea"]), ("raceplan", "Long first", "Full stints first."))
        self.assertEqual(named["stops"], fixed_plan(stop_laps=LONG_FIRST, **RATIO)["stops"])

    def test_whole_laps_are_taken_however_they_are_written(self):
        plan = fixed_plan(stop_laps=LONG_FIRST, **LITRES)
        self.assertEqual(fixed_plan(stop_laps=(30, 60, 90), **LITRES), plan)
        self.assertEqual(fixed_plan(stop_laps=[30.0, 60.0, 90.0], **LITRES), plan)

    def test_a_team_keeps_the_planned_laps_and_gets_its_driver_swaps(self):
        # A driver's longest stint (40 min, 24 laps) moves the stops of the other plans, not these:
        # the plan is as the driver set it, and says that a stint is over.
        crew = teammod.Crew(names=("Driver 1", "Driver 2"), current=0, driven_s=(0.0, 0.0), block_s=0.0,
                            lap_s=100.0, max_stint_s=2400.0)
        self.assertEqual(col(build_plans(**LITRES, crew=crew)[0], "lap"), [24, 47, 70, 93])
        plan = fixed_plan(stop_laps=LONG_FIRST, **LITRES, crew=crew)
        self.assertEqual(col(plan, "lap"), LONG_FIRST)
        self.assertEqual(plan["stops"][0]["swap_to"], "Driver 2")
        self.assertEqual([d["name"] for d in plan["drivers"]], ["Driver 1", "Driver 2"])
        self.assertIn("over the maximum", plan["drivers_note"])
        # A last stint over the maximum (30 laps from lap 64) is the plan's own too: no stop is added.
        plan = fixed_plan(stop_laps=[20, 40, 64], **LITRES, crew=crew)
        self.assertEqual(col(plan, "lap"), [20, 40, 64])
        self.assertIn("over the maximum", plan["drivers_note"])


class NoneTests(unittest.TestCase):
    def test_a_stop_the_car_cannot_reach_on_what_it_carries(self):
        # 50 L is 15.3 laps: lap 15 with the reserve, not lap 16.
        self.assertIsNone(fixed_plan(stop_laps=[16, 46, 76], **dict(LITRES, fuel_l=50.0)))
        self.assertIsNotNone(fixed_plan(stop_laps=[15, 45, 75], **dict(LITRES, fuel_l=50.0)))
        # Energy runs out first here: 40% is 12.2 laps.
        self.assertIsNone(fixed_plan(stop_laps=[13, 43, 73], **dict(RATIO, energy_pct=40.0)))
        self.assertIsNotNone(fixed_plan(stop_laps=[12, 42, 72], **dict(RATIO, energy_pct=40.0)))

    def test_a_stop_at_the_end_of_this_lap_reached_with_less_than_the_reserve_is_taken_when_it_is_to_be_made(self):
        # Lap 30, just past the line, 3.6 L in the car: 1.10 laps, so the pits at the end of the lap
        # (0.98 of a lap away) are reached with 0.12 of a lap in hand, under the reserve. The stop is
        # to be made (made_now): it is taken, and its fill is sized from the 0.4 L the car will have
        # left there, 0.4 L more than with 4.0 L in the car now. Every other rule is the same.
        now = dict(LITRES, current_lap=30, lap_frac=0.02, laps_to_finish=64.98, fuel_l=3.6)
        self.assertIsNone(fixed_plan(stop_laps=[30, 60, 90], **now))
        got = fixed_plan(stop_laps=[30, 60, 90], made_now=True, **now)
        self.assertEqual(col(got, "lap"), [30, 60, 90])
        more = fixed_plan(stop_laps=[30, 60, 90], **dict(now, fuel_l=4.0))
        self.assertEqual(more, fixed_plan(stop_laps=[30, 60, 90], made_now=True, **dict(now, fuel_l=4.0)))
        self.assertAlmostEqual(got["stops"][0]["add_l"] - more["stops"][0]["add_l"], 0.4, delta=0.1001)
        self.assertEqual(col(got, "add_l")[1:], col(more, "add_l")[1:])
        # Only this lap's stop, and only while the pits are reached at all.
        self.assertIsNone(fixed_plan(stop_laps=[31, 60, 90], made_now=True, **dict(now, fuel_l=3.6 + 3.27)))
        self.assertIsNotNone(fixed_plan(stop_laps=[31, 60, 90], made_now=True, **dict(now, fuel_l=3.6 + 3.27 + 0.6)))
        self.assertIsNone(fixed_plan(stop_laps=[30, 60, 90], made_now=True, **dict(now, fuel_l=3.1)))
        # Anything but True is the rule for every stop.
        self.assertIsNone(fixed_plan(stop_laps=[30, 60, 90], made_now=1, **now))

    def test_a_stint_longer_than_a_full_load(self):
        for car, race in CARS.items():
            with self.subTest(car=car):
                self.assertIsNone(fixed_plan(stop_laps=[30, 61, 91], **race))       # 31 laps from lap 30
                self.assertIsNone(fixed_plan(stop_laps=[20, 40, 62], **race))       # 32 laps to the flag
                self.assertIsNotNone(fixed_plan(stop_laps=[20, 40, 64], **race))

    def test_laps_that_do_not_get_the_car_to_the_finish(self):
        for car, race in CARS.items():
            with self.subTest(car=car):
                self.assertIsNone(fixed_plan(stop_laps=[30, 60], **race))           # 34 laps from lap 60
                self.assertIsNone(fixed_plan(stop_laps=[], **race))
                # Every stop behind, and what is in the car does not last.
                late = dict(race, current_lap=70, lap_frac=0.0, laps_to_finish=25.0, fuel_l=40.0)
                self.assertIsNone(fixed_plan(stop_laps=LONG_FIRST[:2], **late))

    def test_a_stop_on_the_last_lap_or_after_the_finish(self):
        self.assertIsNotNone(fixed_plan(stop_laps=[30, 60, 90, 93], **LITRES))       # the last time past the pits
        self.assertIsNone(fixed_plan(stop_laps=[30, 60, 90, 94], **LITRES))          # the end of lap 94 is the finish
        self.assertIsNone(fixed_plan(stop_laps=[30, 60, 90, 120], **LITRES))
        # The race turned out shorter than the plan: its last stop is past the flag.
        self.assertIsNone(fixed_plan(stop_laps=LONG_FIRST, **dict(LITRES, laps_to_finish=88.0)))
        # On the last lap a stop still planned for it is not made.
        last = dict(LITRES, current_lap=94, lap_frac=0.2, laps_to_finish=0.8, fuel_l=5.0)
        self.assertIsNone(fixed_plan(stop_laps=[94], **last))
        self.assertEqual(fixed_plan(stop_laps=LONG_FIRST, **last)["stops"], [])

    def test_laps_that_are_not_whole_numbers_in_order(self):
        for laps in ([60, 30, 90], [30, 30, 60], [30.5, 60, 90], [True, 60, 90], ["30", 60, 90], "30", None, 30,
                     [None], [float("nan")], [float("inf")], [[30], 60]):
            with self.subTest(laps=laps):
                self.assertIsNone(fixed_plan(stop_laps=laps, **LITRES))

    def test_no_figures_to_plan_on_is_none_and_never_an_error(self):
        self.assertIsNone(fixed_plan(stop_laps=LONG_FIRST, **dict(LITRES, fuel_per_lap=None)))     # no burn figure yet
        self.assertIsNone(fixed_plan(stop_laps=LONG_FIRST, **dict(LITRES, laps_to_finish=None)))   # no race length yet
        self.assertIsNone(fixed_plan(stop_laps=LONG_FIRST, **dict(LITRES, fuel_l=None)))
        self.assertIsNone(fixed_plan(stop_laps=LONG_FIRST, **dict(LITRES, capacity_l="100")))
        self.assertIsNone(fixed_plan(stop_laps=LONG_FIRST))
        self.assertIsNone(fixed_plan(stop_laps=LONG_FIRST, **LITRES, assume=Assumptions(refuel_l_per_s=0.0)))
        # A tyre list that is not one of True, False and None per stop: the rules decide there.
        odd = fixed_plan(stop_laps=LONG_FIRST, new_tyres=["yes", 1, 0, True, False], **LITRES)
        self.assertEqual(col(odd, "new_tyres"), [None, None, None])

    def test_an_assume_a_crew_or_a_change_that_is_not_one_is_none_and_never_an_error(self):
        short = teammod.Crew(names=("Driver 1", "Driver 2"), current=0, driven_s=(), block_s=0.0, lap_s=100.0)
        lost = teammod.Crew(names=("Driver 1", "Driver 2"), current=5, driven_s=(0.0,), block_s=0.0, lap_s=100.0)
        for more in ({"assume": "x"}, {"assume": 7}, {"crew": 5}, {"crew": "team"}, {"crew": short}, {"crew": lost},
                     {"change": "wet"}, {"change": ["wet"]}, {"change": {"to": "wet", "laps_max": "x"}}):
            with self.subTest(more=more):
                self.assertIsNone(fixed_plan(stop_laps=LONG_FIRST, **LITRES, **more))


class TheOtherPlansTests(unittest.TestCase):
    """build_plans and follow_plan as they were before fixed_plan was added (recorded from the code
    before it): every plan's key and time cost, and every stop's lap, laps to it, litres, energy
    target, tyres, time, ratio and litres after."""

    RACES = {
        "litres": dict(current_lap=10, lap_frac=0.0, laps_to_finish=30.0, fuel_l=30.0, fuel_per_lap=3.0, capacity_l=90.0),
        "energy": dict(current_lap=5, lap_frac=0.3, laps_to_finish=40.7, fuel_l=60.0, fuel_per_lap=3.17,
                       capacity_l=90.0, energy_pct=71.0, energy_per_lap=4.4, yellow=True),
        "ratio": dict(current_lap=10, lap_frac=0.5, laps_to_finish=40.5, fuel_l=50.0, fuel_per_lap=2.844,
                      capacity_l=120.0, energy_pct=52.0, energy_per_lap=3.018, fuel_ratio_lap=0.95),
        "tyres": dict(current_lap=1, lap_frac=0.0, laps_to_finish=85.0, fuel_l=90.0, fuel_per_lap=3.0, capacity_l=90.0,
                      tyre_tread=100.0, tyre_rate=1.5, tyre_sets_left=5),
    }
    # Per race: build_plans' plans, then a stop locked four laps on with new tyres, then running
    # long while saving 2%.
    WAS = {
        "litres": [("long", 69.3, [(18, 9.0, 64.5, None, None, 69, None, None)]),
                   ("now", 68.6, [(10, 1.0, 63.0, None, None, 69, None, None)]),
                   ("locked", 69.3, [(14, 5.0, 64.5, None, None, 69, None, None)]),
                   ("locked", 73.9, [(19, 10.0, 62.6, None, None, 68, None, None)])],
        "energy": [("long", 116.7, [(20, 15.7, 61.8, 100, None, 71, None, None),
                                    (42, 22.0, 12.0, 20, None, 45, None, None)]),
                   ("now", 88.0, [(5, 0.7, 14.3, 100, None, 21, None, None),
                                  (27, 22.0, 59.5, 86, None, 67, None, None)]),
                   ("save", 98.3, [(21, 16.7, 61.0, 100, None, 71, None, None)]),
                   ("locked", 113.5, [(9, 4.7, 26.9, 100, None, 52, None, None),
                                      (31, 22.0, 46.8, 68, None, 61, None, None)]),
                   ("locked", 122.7, [(20, 15.7, 60.8, 100, None, 71, None, None),
                                      (43, 23.0, 10.3, 15, None, 45, None, None)])],
        "ratio": [("long", 71.9, [(26, 16.5, 70.1, 77, None, 72, 0.95, 73.2)]),
                  ("now", 111.9, [(10, 0.5, 46.4, 100, None, 61, 0.95, 95.0),
                                  (42, 32.0, 23.8, 29, None, 51, 0.96, 27.8)]),
                  ("locked", 112.0, [(14, 4.5, 57.8, 100, None, 66, 0.95, 95.0),
                                     (46, 32.0, 12.5, 17, None, 46, 0.97, 16.5)]),
                  ("locked", 77.9, [(26, 16.5, 67.2, 75, None, 71, 0.95, 71.2)])],
        "tyres": [("long", 193.0, [(29, 29.0, 87.0, None, True, 98, None, None),
                                   (58, 29.0, 82.5, None, True, 96, None, None)]),
                  ("now", 251.0, [(1, 1.0, 3.0, None, True, 59, None, None),
                                  (30, 29.0, 87.0, None, True, 98, None, None),
                                  (59, 29.0, 79.5, None, True, 94, None, None)]),
                  ("locked", 251.0, [(5, 5.0, 15.0, None, True, 65, None, None),
                                     (34, 29.0, 87.0, None, True, 98, None, None),
                                     (63, 29.0, 67.5, None, True, 89, None, None)]),
                  ("locked", 206.0, [(30, 30.0, 88.2, None, True, 98, None, None),
                                     (60, 30.0, 76.1, None, True, 93, None, None)])],
    }

    @staticmethod
    def digest(plan):
        return (plan["key"], plan["est_time_cost_s"],
                [(s["lap"], s["in_laps"], s["add_l"], s["energy_to_pct"], s["new_tyres"], s["est_stop_s"],
                  s["fuel_ratio"], s["fuel_after_l"]) for s in plan["stops"]])

    def now(self, race):
        return [self.digest(p) for p in build_plans(**race)] + \
               [self.digest(follow_plan(stop_lap=race["current_lap"] + 4, fresh_tyres=True, **race)),
                self.digest(follow_plan(stop_lap=None, save_pct=2.0, **race))]

    def test_build_plans_and_follow_plan_give_what_they_gave_before(self):
        for name, race in self.RACES.items():
            with self.subTest(race=name):
                self.assertEqual(self.now(race), self.WAS[name])

    def test_working_out_a_fixed_plan_does_not_touch_the_others(self):
        for name, race in self.RACES.items():
            with self.subTest(race=name):
                before = (build_plans(**race), follow_plan(stop_lap=race["current_lap"] + 4, **race))
                given = dict(race)
                fixed_plan(stop_laps=[race["current_lap"] + 2, race["current_lap"] + 20], new_tyres=[True, None], **race)
                self.assertEqual(race, given)                     # the caller's figures are not changed
                self.assertEqual((build_plans(**race), follow_plan(stop_lap=race["current_lap"] + 4, **race)), before)



class AskBernieChoiceTests(unittest.TestCase):
    """What Ask Bernie's app sums take from fixed_plan (bernie.app_sums): the first stop's fill as given
    (`first_fill`), and the race walked on after the planned stops as build_plans walks it
    (`free_after`)."""

    def test_a_given_fill_is_what_the_first_stop_takes_and_times(self):
        own = fixed_plan(stop_laps=[30, 50], free_after=True, **LITRES)
        more = fixed_plan(stop_laps=[30, 50], free_after=True,
                          first_fill={"add_l": own["stops"][0]["add_l"] + 20.0}, **LITRES)
        self.assertEqual(more["stops"][0]["add_l"], round(own["stops"][0]["add_l"] + 20.0, 1))
        a = Assumptions()
        self.assertAlmostEqual(more["stops"][0]["est_stop_s"] - own["stops"][0]["est_stop_s"],
                               20.0 / a.refuel_l_per_s, delta=1.0)
        self.assertGreater(more["est_time_cost_s"], own["est_time_cost_s"] - 1.0)
        # Never more than the tank has room for.
        full = fixed_plan(stop_laps=[30, 50], free_after=True, first_fill={"add_l": 500.0}, **LITRES)
        fuel_at_30 = LITRES["fuel_l"] - full["stops"][0]["in_laps"] * LITRES["fuel_per_lap"]
        self.assertLessEqual(full["stops"][0]["add_l"], round(LITRES["capacity_l"] - fuel_at_30, 1) + 0.1)
        # A fill that does not reach the next planned stop: no plan.
        self.assertIsNone(fixed_plan(stop_laps=[30, 50], free_after=True, first_fill={"add_l": 10.0}, **LITRES))

    def test_after_the_planned_stops_the_race_is_walked_on(self):
        # One planned stop that cannot reach the finish of 94 laps: without free_after no plan, with it
        # the stops after are where the car runs out, as build_plans places them.
        self.assertIsNone(fixed_plan(stop_laps=[30], **LITRES))
        walked = fixed_plan(stop_laps=[30], free_after=True, **LITRES)
        self.assertEqual(col(walked, "lap")[0], 30)
        self.assertEqual(walked["stop_count"], 3)
        self.assertEqual(col(walked, "lap"), col(follow_plan(stop_lap=30, **LITRES), "lap"))
        # Left out, nothing changes.
        self.assertEqual(fixed_plan(stop_laps=LONG_FIRST, **LITRES),
                         fixed_plan(stop_laps=LONG_FIRST, first_fill=None, free_after=False, **LITRES))

    def test_an_energy_target_with_a_fuel_ratio_fills_to_target_times_ratio(self):
        own = fixed_plan(stop_laps=[30], free_after=True, **RATIO)
        first = own["stops"][0]
        less = fixed_plan(stop_laps=[30], free_after=True,
                          first_fill={"energy_to_pct": 90, "fuel_ratio": first["fuel_ratio"]}, **RATIO)
        s = less["stops"][0]
        self.assertEqual((s["energy_to_pct"], s["fuel_ratio"]), (90, first["fuel_ratio"]))
        self.assertAlmostEqual(s["fuel_after_l"], min(RATIO["capacity_l"], 90 * first["fuel_ratio"]), delta=0.11)


if __name__ == "__main__":
    unittest.main()
