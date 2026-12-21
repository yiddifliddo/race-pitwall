"""The race plan (raceplan.py): the figures, the race length, the pit spreads and the plan kept.

The owner's example runs through these tests: a race of 94 laps in a car whose full load does 30
laps is three full stints and four laps (long first), six laps, two full stints and 28 laps (short
first: the last stint keeps room for the two laps more every race plan allows, EXTRA_LAPS), or four
stints of 23 or 24 laps (even). And the owner's own garage screen: a GT3 on virtual energy 88%
(29.7 laps), fuel ratio 0.84, 73.9 L carried.

Nothing here opens a port, plays a sound or writes outside a temporary folder.
"""
import ast
import json
import math
import os
import random
import re
import sys
import tempfile
import threading
import unittest
from collections import Counter
from itertools import product
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import raceplan  # noqa: E402
from race_engineer.plans import RESERVE_LAPS, Assumptions, fixed_plan, stint_ratio  # noqa: E402
from race_engineer.stoptime import LaneBook  # noqa: E402
from race_engineer.undercut import COLD_TYRE_S, FUEL_S_PER_L  # noqa: E402

MARGIN = 0.5                # the margin every fill carries
FINISH = 1.0                # Assumptions.finish_margin_laps

SLACK = raceplan.SLACK_LAPS  # no spread plans a stint closer than this to the edge of its load

# Three cars with a 30-lap load: a full load is 30.86 laps, and 30 laps is the longest stint a spread
# gives it, to a stop (30.86 less the 0.15 reserve and the 0.3 slack is 30.41) or to the finish (less
# the 0.5 margin and the slack: 30.06). Not 31. (The load was 30.58 laps, 3.27 a lap, before the
# spreads kept their slack: on that load the longest last stint is 29 laps, and the owner's four laps
# and three full stints would be five laps, two of 30 and one of 29.)
# A car filled in litres, 3.24 L a lap from a 100 L tank;
LITRES = {"fuel_per_lap": 3.24, "capacity_l": 100.0}
# a car with virtual energy, 3.24% a lap, and a fuel item in its pit menu;
ENERGY = {"fuel_per_lap": 2.87, "capacity_l": 110.0, "energy_per_lap": 3.24}
# and the same car with a fuel ratio in its pit menu.
RATIO = dict(ENERGY, fuel_ratio_lap=0.89)
CARS = {"litres": LITRES, "energy": ENERGY, "ratio": RATIO}
# The owner's GT3: 2.96% of energy a lap (the game's own "Estimate"), 0.84 L for each 1%.
GT3 = {"fuel_per_lap": 2.45, "capacity_l": 100.0, "energy_per_lap": 2.96, "fuel_ratio_lap": 0.84}
# Tyres that wear 1% a lap: a set is at the 25% wear limit after 75 laps.
WORN = dict(LITRES, wear_per_lap=1.0)


def by_key(found):
    return {s["key"]: s for s in found}


def stint_laps(spread):
    return [s["laps"] for s in spread["stints"]]


def in_hand(fig, spread, formation=0.0):
    """What a spread's own figures leave in the car: the laps in hand (on whichever runs out first,
    fuel or energy) on reaching each stop, and at the finish."""
    fpl, epl = fig["fuel_per_lap"], fig.get("energy_per_lap")
    fuel = spread["start"]["fuel_l"] - formation * fpl
    energy = None if epl is None else spread["start"]["energy_pct"] - formation * epl
    out = []

    def laps():
        return fuel / fpl if epl is None else min(fuel / fpl, energy / epl)

    for stint, stop in zip(spread["stints"], spread["stops"]):
        fuel -= stint["laps"] * fpl
        if epl is not None:
            energy -= stint["laps"] * epl
        out.append(laps())
        fuel += stop["add_l"]
        if epl is not None:
            energy = stop["energy_to_pct"]
    return out, laps() - spread["stints"][-1]["laps"]


def lap_by_lap(fig, spread, formation=0.0, cold=COLD_TYRE_S):
    """The time a spread loses on track, added up one lap at a time: the fade at the age of the set
    and the weight of the fuel on board at the middle of each lap, and a cold out-lap for each new set."""
    fade = fig.get("fade_s_per_lap", raceplan.FADE_S_PER_LAP)
    fpl = fig["fuel_per_lap"]
    fuel, age, lost = spread["start"]["fuel_l"] - formation * fpl, formation, 0.0
    for i, stint in enumerate(spread["stints"]):
        if i:
            fuel += spread["stops"][i - 1]["add_l"]
            if spread["stops"][i - 1]["new_tyres"]:
                age = 0.0
                lost += cold
        for _ in range(stint["laps"]):
            lost += fade * (age + 0.5) + fig.get("fuel_s_per_l", FUEL_S_PER_L) * (fuel - fpl / 2.0)
            fuel -= fpl
            age += 1.0
    return lost


def full_load(fig):
    """The laps a full load lasts, worked out here: the tank, or 100% of energy with the fuel beside
    it (a fuel ratio: 100 x the ratio the stint takes, never more than the tank)."""
    fpl, epl, cap = fig["fuel_per_lap"], fig.get("energy_per_lap"), fig["capacity_l"]
    if epl is None:
        return cap / fpl
    fuel = cap
    if fig.get("fuel_ratio_lap") is not None:
        fuel = min(cap, 100.0 * stint_ratio(energy_to_pct=100.0, fuel_per_lap=fpl, energy_per_lap=epl,
                                            lap_ratio=fig["fuel_ratio_lap"], capacity_l=cap)[0])
    return min(fuel / fpl, 100.0 / epl)


def random_car(rng, wear=False):
    """A car filled in litres, one with virtual energy and a fuel item, or one with a fuel ratio."""
    kind = rng.choice(["litres", "energy", "ratio"])
    fpl = round(rng.uniform(1.5, 5.5), 2)
    fig = {"fuel_per_lap": fpl, "capacity_l": float(rng.choice([45, 60, 75, 90, 100, 110, 120]))}
    if kind != "litres":
        fig["energy_per_lap"] = round(rng.uniform(1.5, 7.5), 2)
    if kind == "ratio":
        fig["fuel_ratio_lap"] = round(fpl / fig["energy_per_lap"] * rng.uniform(1.0, 1.05), 3)
    if wear:
        fig["wear_per_lap"] = round(rng.uniform(0.4, 4.0), 2)
    return kind, fig


def from_the_start(fig, spread, laps, formation=0.0, **more):
    """plans.fixed_plan for a spread's stops and tyre choices in a race of `laps` laps, from the
    load the spread starts on, set as the garage takes it, with the formation laps driven. (A fuel
    ratio: the game carries energy x ratio, never more than the tank.)"""
    fpl, epl, start = fig["fuel_per_lap"], fig.get("energy_per_lap"), spread["start"]
    fuel = start["fuel_l"]
    if start["fuel_ratio"] is not None:
        fuel = min(fig["capacity_l"], start["energy_pct"] * start["fuel_ratio"])
    race = dict(current_lap=1, lap_frac=0.0, laps_to_finish=float(laps), fuel_l=fuel - formation * fpl, fuel_per_lap=fpl,
                capacity_l=fig["capacity_l"], fuel_ratio_lap=fig.get("fuel_ratio_lap"))
    if epl is not None:
        race.update(energy_pct=start["energy_pct"] - formation * epl, energy_per_lap=epl)
    if fig.get("wear_per_lap"):
        race.update(tyre_tread=100.0 - formation * fig["wear_per_lap"], tyre_rate=fig["wear_per_lap"], tyre_change_pct=None)
    race.update(more)
    return fixed_plan(stop_laps=spread["stop_laps"], new_tyres=spread["new_tyres"], **race)


class OwnersExampleTests(unittest.TestCase):
    """94 laps on a 30-lap load, three ways."""

    def test_94_laps_on_a_30_lap_load_is_long_first_short_first_and_an_even_split(self):
        for car, fig in CARS.items():
            with self.subTest(car=car):
                found = by_key(raceplan.spreads(race_laps=94, fig=fig))
                self.assertEqual(set(found), {"long_first", "short_first", "even"})
                self.assertEqual(stint_laps(found["long_first"]), [30, 30, 30, 4])
                self.assertEqual(found["long_first"]["stop_laps"], [30, 60, 90])
                # (Four laps and three full stints before every plan kept room for two laps more:
                # the stint to the finish is 28 now, so the race of 96 laps fits it too.)
                self.assertEqual(stint_laps(found["short_first"]), [6, 30, 30, 28])
                self.assertEqual(found["short_first"]["stop_laps"], [6, 36, 66])
                self.assertEqual(stint_laps(found["even"]), [24, 23, 24, 23])
                self.assertEqual(found["even"]["stop_laps"], [24, 47, 71])
                for spread in found.values():
                    self.assertEqual(spread["stop_count"], 3)
                    self.assertEqual([s["lap"] for s in spread["stops"]], spread["stop_laps"])
                    self.assertEqual(sum(stint_laps(spread)), 94)
                    self.assertEqual(spread["name"], raceplan.NAMES[spread["key"]])

    def test_every_spread_finishes_the_race_with_the_reserves(self):
        for car, fig in CARS.items():
            for spread in raceplan.spreads(race_laps=94, fig=fig):
                with self.subTest(car=car, key=spread["key"]):
                    at_stops, at_finish = in_hand(fig, spread)
                    self.assertEqual(len(at_stops), 3)
                    for left in at_stops:               # (0.03: the litres shown are rounded to 0.1)
                        self.assertGreaterEqual(left, RESERVE_LAPS - 0.03)
                        # And no load for the rest of the race: the reserve and the margin, and at most a
                        # third of a lap more (the start energy is a whole percent, rounded up).
                        self.assertLessEqual(left, RESERVE_LAPS + MARGIN + 0.35)
                    self.assertGreaterEqual(at_finish, MARGIN - 0.2)
                    self.assertLessEqual(at_finish, MARGIN + FINISH + 0.2)

    def test_the_stops_are_the_ones_the_race_itself_works_out(self):
        # Each spread's stops are plans.fixed_plan's for its laps and tyres, from the start load.
        spread = by_key(raceplan.spreads(race_laps=94, fig=RATIO))["even"]
        # 24 laps with the margin and the reserve: 24.65 x 3.24 = 79.9%, so 80%, at a ratio of 0.90.
        self.assertEqual(spread["start"], {"energy_pct": 80, "energy_laps": 24.7, "fuel_ratio": 0.9, "fuel_l": 72.0,
                                           "fuel_laps": 25.1})
        plan = fixed_plan(stop_laps=[24, 47, 71], new_tyres=spread["new_tyres"], current_lap=1, lap_frac=0.0,
                          laps_to_finish=94.0, fuel_l=80 * 0.9, fuel_per_lap=2.87, capacity_l=110.0, energy_pct=80.0,
                          energy_per_lap=3.24, fuel_ratio_lap=0.89)
        self.assertEqual(spread["stops"], plan["stops"])
        # 23.65 laps are 76.6%, 24.65 laps 79.9%, and the 24.5 laps of the last fill 79.4%.
        self.assertEqual([s["energy_to_pct"] for s in spread["stops"]], [77, 80, 79])
        self.assertEqual([s["fuel_ratio"] for s in spread["stops"]], [0.9, 0.9, 0.9])
        self.assertEqual(spread["pit_time_s"], plan["est_time_cost_s"])

    def test_the_spreads_are_listed_quickest_first_and_each_says_how_far_off_it_is(self):
        for car, fig in CARS.items():
            with self.subTest(car=car):
                found = raceplan.spreads(race_laps=94, fig=dict(fig, wear_per_lap=1.0))
                totals = [s["total_s"] for s in found]
                self.assertEqual(totals, sorted(totals))
                self.assertEqual(found[0]["vs_best_s"], 0.0)
                for s in found:
                    self.assertAlmostEqual(s["total_s"], s["pit_time_s"] + s["track_time_s"], delta=0.11)
                    self.assertAlmostEqual(s["vs_best_s"], s["total_s"] - totals[0], delta=0.11)

    def test_short_first_starts_light_and_puts_in_at_its_stops_what_it_did_not_start_with(self):
        found = by_key(raceplan.spreads(race_laps=94, fig=LITRES))
        # 30 laps with the margin and the reserve: 30.65 x 3.24 = 99.31 L, the next 0.1 L up.
        self.assertEqual(found["long_first"]["start"]["fuel_l"], 99.4)
        # Six laps with the margin and the reserve: 6.65 x 3.24 = 21.55 L, the next 0.1 L up. (Four
        # laps and 15.1 L before every plan kept room for two laps more at the finish.)
        self.assertEqual(found["short_first"]["start"]["fuel_l"], 21.6)
        # Then the 99.31 L for 30 laps, with 2.14 L left in the car: 97.17 L, the next 0.1 L up.
        self.assertEqual(found["short_first"]["stops"][0]["add_l"], 97.2)
        more = sum(s["add_l"] for s in found["short_first"]["stops"]) - sum(s["add_l"] for s in found["long_first"]["stops"])
        self.assertGreater(more, 75.0)                      # most of the 77.8 L it started without
        self.assertGreater(found["short_first"]["pit_time_s"], found["long_first"]["pit_time_s"] + 30)

    def test_the_same_race_gives_the_same_spreads_every_time(self):
        first = raceplan.spreads(race_laps=94, fig=RATIO, tyre_sets=4, formation_laps=1)
        self.assertEqual(first, raceplan.spreads(race_laps=94, fig=RATIO, tyre_sets=4, formation_laps=1))
        self.assertEqual(json.loads(json.dumps(first)), first)                     # plain data, for the page


class StartLoadTests(unittest.TestCase):
    def test_a_gt3_starts_on_the_energy_the_laps_the_ratio_and_the_litres_the_garage_shows(self):
        # A full load is 33.78 laps: 33 laps to a stop, and 30 to the finish (33.78 less the 0.5
        # margin and the 0.3 slack is 32.98, less the two laps more every race plan has room for).
        # So 59 laps short first is 29 laps then 30. (It was 62 laps, 29 and 33, before the spreads
        # kept their slack, and 61 laps, 29 and 32, before they kept room for two laps more.) For 29
        # laps with the margin and the reserve, 29.65 x 2.96 = 87.8%: 88%, which the game shows as
        # 29.7 laps. The ratio is 0.84 and the game carries 88 x 0.84 = 73.9 L.
        spread = by_key(raceplan.spreads(race_laps=59, fig=GT3))["short_first"]
        self.assertEqual(stint_laps(spread), [29, 30])
        self.assertEqual(spread["start"], {"energy_pct": 88, "energy_laps": 29.7, "fuel_ratio": 0.84, "fuel_l": 73.9,
                                           "fuel_laps": 30.2})
        # In the game's own order: energy, laps, fuel ratio, litres.
        self.assertEqual(list(spread["start"])[:4], ["energy_pct", "energy_laps", "fuel_ratio", "fuel_l"])

    def test_the_litres_are_the_energy_times_the_ratio_as_the_game_works_them_out(self):
        for fig, laps in ((GT3, 62), (GT3, 150), (RATIO, 94), (RATIO, 40)):
            for spread in raceplan.spreads(race_laps=laps, fig=fig):
                with self.subTest(laps=laps, key=spread["key"]):
                    start = spread["start"]
                    self.assertEqual(start["fuel_l"], round(start["energy_pct"] * start["fuel_ratio"], 1))
                    self.assertEqual(start["energy_laps"], round(start["energy_pct"] / fig["energy_per_lap"], 1))
                    self.assertGreaterEqual(start["fuel_laps"], start["energy_laps"])   # the fuel never runs out first

    def test_the_start_energy_is_the_next_whole_percent_up_never_the_nearest(self):
        # Four laps with the margin and the reserve: 4.65 x 3.24 = 15.1%. 15% would not last them: 16%.
        # (92 laps, short first four laps then 30, 30 and 28: at 94 laps the short stint is six laps
        # now that every plan keeps room for two laps more, and 21.5% rounds up either way.)
        for car, fig in (("energy", ENERGY), ("ratio", RATIO)):
            with self.subTest(car=car):
                found = by_key(raceplan.spreads(race_laps=92, fig=fig))["short_first"]
                self.assertEqual(stint_laps(found), [4, 30, 30, 28])
                start = found["start"]
                self.assertEqual((start["energy_pct"], start["energy_laps"]), (16, 4.9))
                self.assertGreaterEqual(start["energy_pct"], (4 + MARGIN + RESERVE_LAPS) * 3.24)
                self.assertLess(round((4 + MARGIN + RESERVE_LAPS) * 3.24), (4 + MARGIN + RESERVE_LAPS) * 3.24)

    def test_the_litres_a_ratio_gives_are_never_more_than_the_tank_holds(self):
        # An 80.5 L tank is 28.05 laps: 27 laps with the reserves want 90% of energy, and 90 x 0.90 is
        # 81.0 L. The game fills the tank and no more, and so does the load the spread starts on.
        spread = by_key(raceplan.spreads(race_laps=94, fig=dict(RATIO, capacity_l=80.5)))["long_first"]
        self.assertEqual(stint_laps(spread), [27, 27, 27, 13])
        self.assertEqual(spread["start"], {"energy_pct": 90, "energy_laps": 27.8, "fuel_ratio": 0.9, "fuel_l": 80.5,
                                           "fuel_laps": 28.0})
        self.assertGreater(spread["start"]["energy_pct"] * spread["start"]["fuel_ratio"], 80.5)
        for stop in spread["stops"]:
            self.assertLessEqual(stop["fuel_after_l"], 80.5)

    def test_a_car_without_virtual_energy_gets_litres_and_laps_only(self):
        for spread in raceplan.spreads(race_laps=94, fig=LITRES):
            start = spread["start"]
            self.assertEqual((start["energy_pct"], start["energy_laps"], start["fuel_ratio"]), (None, None, None))
            self.assertEqual(start["fuel_laps"], round(start["fuel_l"] / 3.24, 1))

    def test_a_formation_lap_is_in_the_start_load(self):
        # (59 laps, not 61: the race of the test above, which moved when every plan kept room for
        # two laps more at the finish.)
        none = by_key(raceplan.spreads(race_laps=59, fig=GT3))["short_first"]
        one = by_key(raceplan.spreads(race_laps=59, fig=GT3, formation_laps=1))["short_first"]
        self.assertEqual(stint_laps(one), [29, 30])
        self.assertEqual(one["start"]["energy_pct"], 91)                # 30.65 laps x 2.96% = 90.7%
        self.assertEqual(one["start"]["energy_pct"] - none["start"]["energy_pct"], 3)
        self.assertEqual(one["stints"][0]["tyre_laps_at_end"], 30.0)    # the tyres did the formation lap too
        at_stops, _ = in_hand(GT3, one, formation=1.0)
        self.assertGreaterEqual(at_stops[0], RESERVE_LAPS)
        # A full load goes a lap less far into the race.
        self.assertEqual(stint_laps(by_key(raceplan.spreads(race_laps=59, fig=GT3))["long_first"]), [33, 26])
        self.assertEqual(stint_laps(by_key(raceplan.spreads(race_laps=59, fig=GT3, formation_laps=1))["long_first"]),
                         [32, 27])

    def test_the_energy_the_driver_has_set_is_what_every_spread_starts_on(self):
        found = raceplan.spreads(race_laps=62, fig=GT3, start_energy_pct=60)
        self.assertTrue(found)
        for spread in found:
            self.assertEqual(spread["start"], {"energy_pct": 60, "energy_laps": 20.3, "fuel_ratio": 0.84,
                                               "fuel_l": 50.4, "fuel_laps": 20.6})
            self.assertLessEqual(spread["stop_laps"][0], 20)            # 60% is 20.3 laps
            self.assertEqual(spread["stop_count"], 2)                   # and 62 laps is then two stops
            self.assertGreaterEqual(in_hand(GT3, spread)[0][0], RESERVE_LAPS - 0.03)

    def test_a_race_the_car_does_without_a_stop_has_one_spread_and_a_load_for_the_finish(self):
        found = raceplan.spreads(race_laps=20, fig=LITRES)
        self.assertEqual([s["key"] for s in found], ["no_stop"])
        only = found[0]
        self.assertEqual((only["stop_laps"], only["stops"], only["stop_count"], only["pit_time_s"]), ([], [], 0, 0.0))
        # 20 laps, the margin and the two laps more every race plan has room for: 22.5 x 3.24 =
        # 72.9 L. (69.7 L, a lap more only, before every race was taken as run to the clock.)
        self.assertEqual(only["start"]["fuel_l"], 72.9)
        self.assertIsNotNone(from_the_start(LITRES, only, 22))
        self.assertIsNone(from_the_start(LITRES, only, 23))
        self.assertEqual(only["stints"], [{"laps": 20, "tyres": "new", "tyre_laps_at_end": 20.0}])
        self.assertEqual(only["tyre_sets_used"], 1)


class RaceLengthTests(unittest.TestCase):
    def test_a_race_of_so_many_laps_is_those_laps(self):
        self.assertEqual(raceplan.race_laps(laps=94), {"laps": 94, "from": "laps"})
        self.assertEqual(raceplan.race_laps(laps=94, minutes=60, lap_s=121.0), {"laps": 94, "from": "laps"})

    def test_a_timed_race_is_the_laps_a_car_alone_completes_and_one_more_past_the_clock(self):
        # 60 minutes at 2:01: 29.75 laps on the clock, so the line is crossed for the 30th time after it.
        self.assertEqual(raceplan.race_laps(minutes=60, lap_s=121.0), {"laps": 30, "from": "minutes"})
        # At 2:00 exactly the 30th lap ends as the clock does, and one more is run.
        self.assertEqual(raceplan.race_laps(minutes=60, lap_s=120.0), {"laps": 31, "from": "minutes"})
        self.assertEqual(raceplan.race_laps(minutes=360, lap_s=100.0)["laps"], 217)

    def test_a_timed_race_is_planned_like_one_of_that_many_laps(self):
        laps = raceplan.race_laps(minutes=190, lap_s=121.0)["laps"]
        self.assertEqual(laps, 95)
        found = raceplan.spreads(race_laps=laps, fig=LITRES)
        self.assertEqual(by_key(found)["long_first"]["stop_laps"], [30, 60, 90])
        self.assertEqual(stint_laps(by_key(found)["long_first"]), [30, 30, 30, 5])

    def test_no_length_is_none_and_never_an_error(self):
        for kw in ({}, {"minutes": 60}, {"lap_s": 121.0}, {"laps": 0}, {"laps": "94"}, {"laps": True},
                   {"minutes": -5, "lap_s": 100.0}, {"minutes": 60, "lap_s": 0}, {"laps": float("nan")},
                   {"minutes": float("inf"), "lap_s": 100.0}, {"laps": 10 ** 9}):
            with self.subTest(kw=kw):
                self.assertIsNone(raceplan.race_laps(**kw))

    def test_a_timed_race_needs_minutes_and_a_lap_time_inside_their_ranges(self):
        # 1 to 6000 minutes (what a saved plan may hold) at a lap time of 10 seconds to 30 minutes.
        self.assertEqual(raceplan.race_laps(minutes=1, lap_s=1800.0), {"laps": 1, "from": "minutes"})
        self.assertEqual(raceplan.race_laps(minutes=6000, lap_s=100.0), {"laps": 3601, "from": "minutes"})
        self.assertEqual(raceplan.race_laps(minutes=60, lap_s=10), {"laps": 361, "from": "minutes"})
        for kw in ({"minutes": 0.5, "lap_s": 100.0}, {"minutes": 6000.5, "lap_s": 100.0}, {"minutes": 60, "lap_s": 9.9},
                   {"minutes": 60, "lap_s": 1800.5}, {"minutes": 60, "lap_s": float("nan")},
                   {"minutes": 60, "lap_s": float("inf")}, {"minutes": 60, "lap_s": "121"}, {"minutes": 60, "lap_s": True}):
            with self.subTest(kw=kw):
                self.assertIsNone(raceplan.race_laps(**kw))

    def test_a_number_too_large_to_work_with_is_no_length_and_never_an_error(self):
        for kw in ({"minutes": 1e308, "lap_s": 100.0}, {"minutes": 60, "lap_s": 5e-324}, {"minutes": 60, "lap_s": 1e308},
                   {"minutes": 10 ** 400, "lap_s": 100.0}, {"minutes": 60, "lap_s": 10 ** 400}, {"laps": 10 ** 400},
                   {"laps": -10 ** 400}):
            with self.subTest(kw=str(kw)[:40]):
                self.assertIsNone(raceplan.race_laps(**kw))


class TyreTests(unittest.TestCase):
    def brute(self, fig, spread):
        """Every keep / change combination for a spread's laps, each through fixed_plan and added up a
        lap at a time: (the quickest that stays above the wear limit, its total)."""
        best = None
        for picks in product((False, True), repeat=spread["stop_count"]):
            plan = fixed_plan(stop_laps=spread["stop_laps"], new_tyres=list(picks), current_lap=1, lap_frac=0.0,
                              laps_to_finish=94.0, fuel_l=spread["start"]["fuel_l"], fuel_per_lap=fig["fuel_per_lap"],
                              capacity_l=fig["capacity_l"], tyre_tread=100.0, tyre_rate=fig["wear_per_lap"])
            if plan["tyre_risk"]:
                continue
            total = plan["est_time_cost_s"] + lap_by_lap(fig, dict(spread, stops=plan["stops"]))
            if best is None or total < best[1] - 1e-6:
                best = (list(picks), total)
        return best

    def test_the_tyre_choice_is_the_quickest_of_every_keep_or_change_combination(self):
        for fade in (0.01, 0.03, 0.08, 0.3):
            fig = dict(WORN, fade_s_per_lap=fade)
            for spread in raceplan.spreads(race_laps=94, fig=fig):
                with self.subTest(fade=fade, key=spread["key"]):
                    picks, total = self.brute(fig, spread)
                    self.assertAlmostEqual(spread["total_s"], total, delta=0.16)
                    self.assertEqual(sum(spread["new_tyres"]), sum(picks))      # (two choices can cost the same)
                    self.assertEqual(spread["warnings"], [])

    def test_tyres_that_do_not_fade_are_kept_as_long_as_they_last(self):
        # No fade: a change only costs time, so a set is changed only for the wear limit (75 laps).
        found = by_key(raceplan.spreads(race_laps=94, fig=dict(WORN, fade_s_per_lap=0.0)))
        for spread in found.values():
            self.assertEqual(spread["tyre_sets_used"], 2)
            self.assertLessEqual(max(s["tyre_laps_at_end"] for s in spread["stints"]), 75.0)
        self.assertEqual(found["long_first"]["new_tyres"], [False, True, False])   # 60 laps, then 34

    def test_the_sets_counted_include_the_one_the_car_starts_on(self):
        for spread in raceplan.spreads(race_laps=94, fig=dict(WORN, fade_s_per_lap=0.3)):
            self.assertEqual(spread["new_tyres"], [True] * spread["stop_count"])
            self.assertEqual(spread["tyre_sets_used"], spread["stop_count"] + 1)
            self.assertEqual([s["tyres"] for s in spread["stints"]], ["new"] * (spread["stop_count"] + 1))
            self.assertEqual([s["new_tyres"] for s in spread["stops"]], spread["new_tyres"])

    def test_no_more_sets_are_fitted_than_there_are_and_the_spread_says_what_it_needs(self):
        # 3% a lap: a set lasts 25 laps, so four stints of 23 or 24 laps need four sets.
        fig = dict(LITRES, wear_per_lap=3.0)
        free = by_key(raceplan.spreads(race_laps=94, fig=fig))["even"]
        self.assertEqual((free["new_tyres"], free["tyre_sets_used"], free["warnings"]), ([True, True, True], 4, []))
        enough = by_key(raceplan.spreads(race_laps=94, fig=fig, tyre_sets=4))["even"]
        self.assertEqual((enough["tyre_sets_used"], enough["warnings"]), (4, []))
        short = raceplan.spreads(race_laps=94, fig=fig, tyre_sets=3)
        for spread in short:
            self.assertLessEqual(spread["tyre_sets_used"], 3)
            self.assertIn("A set of tyres is run below the wear limit.", spread["warnings"])
        self.assertEqual(by_key(short)["even"]["warnings"][0], "Needs 4 sets of tyres, you have 3.")
        # One spare set on tyres that fade fast (and last 75 laps): it goes where it saves the most,
        # the middle of the race (60 laps and 34), not the first stop that would like it (30 and 64).
        spare = by_key(raceplan.spreads(race_laps=94, fig=dict(WORN, fade_s_per_lap=0.3), tyre_sets=2))["long_first"]
        self.assertEqual((spare["new_tyres"], spare["tyre_sets_used"], spare["warnings"]), ([False, True, False], 2, []))
        # One set for the whole race: nothing is fitted at any stop.
        one = raceplan.spreads(race_laps=94, fig=fig, tyre_sets=1)
        self.assertTrue(all(not any(s["new_tyres"]) and s["tyre_sets_used"] == 1 for s in one))
        self.assertEqual(by_key(one)["even"]["warnings"][0], "Needs 4 sets of tyres, you have 1.")

    def test_a_spread_that_runs_a_set_below_the_wear_limit_is_listed_after_those_that_do_not(self):
        # 3.2% a lap: a set lasts 23 laps, so the 24-lap stints of the even split go past the limit
        # whatever is fitted. The tyre-life spread has shorter stints and one more stop.
        found = raceplan.spreads(race_laps=94, fig=dict(LITRES, wear_per_lap=3.2))
        first = found[0]
        self.assertEqual((first["key"], first["warnings"], first["vs_best_s"]), ("tyres", [], 0.0))
        self.assertEqual(first["stop_count"], 4)
        self.assertLessEqual(max(stint_laps(first)), 23)
        self.assertLessEqual(max(s["tyre_laps_at_end"] for s in first["stints"]), 23.0)
        for spread in found[1:]:
            self.assertEqual(spread["warnings"], ["A set of tyres is run below the wear limit."])
        # It adds up quicker (a stop fewer) and is still not the one to pick.
        self.assertLess(by_key(found)["even"]["vs_best_s"], 0.0)

    def test_without_a_wear_figure_the_spread_says_the_limit_is_not_checked(self):
        for spread in raceplan.spreads(race_laps=94, fig=LITRES):
            self.assertEqual(spread["warnings"], ["No tyre wear figure yet: the wear limit is not checked."])
        for spread in raceplan.spreads(race_laps=94, fig=WORN):
            self.assertEqual(spread["warnings"], [])

    @staticmethod
    def choices(fig, spread, formation, extra=raceplan.EXTRA_LAPS):
        """Every keep / change combination for a spread's stints, added up here and not by the plan:
        [(the least tread any set is run down to, the new sets fitted, the time lost to the changes
        and to the fade, the choice)], those that change later first. The tread comes off stint by
        stint, as the race works it; the fade over a stint is the sum of fade x the age of the set
        at the middle of each lap, which is fade x (age x laps + laps x laps / 2). The stint to the
        finish is taken `extra` laps longer: the tyres are chosen for the longest race the plan
        allows (EXTRA_LAPS more), and the warnings are for the race as given (0)."""
        laps, wear, fade = stint_laps(spread), fig["wear_per_lap"], fig["fade_s_per_lap"]
        laps = laps[:-1] + [laps[-1] + extra]
        out = []
        for picks in product((False, True), repeat=len(laps) - 1):
            tread, age, low, lost = 100.0 - formation * wear, formation, 100.0, 0.0
            for i, n in enumerate(laps):
                if i and picks[i - 1]:
                    tread, age, lost = 100.0, 0.0, lost + fig["tyre_change_s"] + fig["cold_tyre_s"]
                lost += fade * (age * n + n * n / 2.0)
                age += n
                tread -= n * wear
                low = min(low, tread)
            out.append((low, sum(picks), lost, list(picks)))
        return out

    def test_the_tyre_choice_is_the_quickest_there_is_for_three_to_ten_stops_on_any_car(self):
        rng = random.Random(20261220)
        seen = {}
        for case in range(70):
            stops = 3 + case % 8                             # 3 to 10 of them
            fpl, cap = round(rng.uniform(2.0, 5.0), 2), rng.choice([50.0, 60.0, 75.0, 90.0, 100.0, 110.0])
            full = cap / fpl                                 # the laps in a tank
            # A set lasts from half a tank to three and a half of them; tyres that do not fade, or do.
            fig = {"fuel_per_lap": fpl, "capacity_l": cap, "wear_per_lap": round(75.0 / (rng.uniform(0.5, 3.5) * full), 2),
                   "fade_s_per_lap": rng.choice([0.0, round(rng.uniform(0.0, 0.4), 3)]),
                   "tyre_change_s": rng.choice([8.0, 18.0, 30.0]), "cold_tyre_s": rng.choice([0.0, 2.5, 6.0])}
            sets = rng.choice([None, None, rng.randint(1, stops + 2)])
            form = rng.choice([0.0, 1.0])
            for spread in raceplan.spreads(race_laps=int(full * (stops + rng.uniform(0.2, 0.9))), fig=fig, tyre_sets=sets,
                                           formation_laps=form):
                with self.subTest(case=case, key=spread["key"], fig=fig, sets=sets, laps=stint_laps(spread)):
                    seen[spread["stop_count"]] = seen.get(spread["stop_count"], 0) + 1
                    every = self.choices(fig, spread, form)
                    there = [c for c in every if sets is None or c[1] < sets]       # the set it starts on is one of them
                    safe = [c for c in there if c[0] >= raceplan.TYRE_LIMIT_PCT]
                    mine = next(c for c in every if c[3] == spread["new_tyres"])
                    self.assertIn(mine, there)
                    if safe:
                        best = min(c[2] for c in safe)
                        self.assertGreaterEqual(mine[0], raceplan.TYRE_LIMIT_PCT)
                        self.assertLessEqual(mine[2], best + 1e-6)
                        # Of those that cost the same, the one that changes later.
                        self.assertEqual(mine[3], next(c[3] for c in safe if c[2] <= best + 1e-7))
                        self.assertNotIn("A set of tyres is run below the wear limit.", spread["warnings"])
                    else:
                        # Nothing stays above the limit: the choice that goes least far below it, and
                        # the quickest of those.
                        top = max(c[0] for c in there)
                        self.assertGreaterEqual(mine[0], top - 1e-6)
                        self.assertLessEqual(mine[2], min(c[2] for c in there if c[0] >= top - 1e-7) + 1e-6)
                        # The warning is for the race as given: a set that goes below the limit only
                        # if the race runs two laps long is not warned of.
                        given = next(c for c in self.choices(fig, spread, form, 0) if c[3] == spread["new_tyres"])
                        self.assertEqual("A set of tyres is run below the wear limit." in spread["warnings"],
                                         given[0] < raceplan.TYRE_LIMIT_PCT)
                    need = min((c[1] for c in every if c[0] >= raceplan.TYRE_LIMIT_PCT), default=None)
                    short = sets is not None and need is not None and need + 1 > sets
                    self.assertEqual([w for w in spread["warnings"] if w.startswith("Needs")],
                                     [f"Needs {need + 1} sets of tyres, you have {sets}."] if short else [])
        for stops in range(3, 11):                           # every count was looked at, and more than once
            self.assertGreaterEqual(seen.get(stops, 0), 8, seen)

    def test_nine_stops_take_the_new_sets_they_need_and_not_nine(self):
        # 4.79 L a lap from a 60 L tank is 12 laps a stint, so 112 laps are nine stops. At 3.38% a lap
        # a set lasts 22 laps: two stints of 11, but not 12 and 11. No fade: a change only costs time.
        # The stint to the finish has room for two laps more (9 laps, 11 if the race runs long), so
        # the even split is four of 12 first, on a new set each, then two stints a set: 11 and 9 on
        # the last set is 20 laps, 22 if the race runs two laps long. (Before every plan kept that
        # room it was 12, then 11s, on six sets: five new.)
        fig = {"fuel_per_lap": 4.79, "capacity_l": 60.0, "wear_per_lap": 3.38, "fade_s_per_lap": 0.0}
        found = by_key(raceplan.spreads(race_laps=112, fig=fig))
        even = found["even"]
        self.assertEqual(stint_laps(even), [12, 12, 12, 12, 11, 11, 11, 11, 11, 9])
        self.assertEqual(even["new_tyres"], [True, True, True, True, False, True, False, True, False])
        self.assertEqual((sum(even["new_tyres"]), even["tyre_sets_used"], even["warnings"]), (6, 7, []))
        self.assertEqual([s["tyre_laps_at_end"] for s in even["stints"]], [12.0, 12.0, 12.0, 12.0, 11.0, 22.0, 11.0, 22.0,
                                                                         11.0, 20.0])
        # No new set for a last stint that does not need one: four laps after twelve are 16 on the set.
        self.assertEqual(stint_laps(found["long_first"]), [12] * 9 + [4])
        self.assertEqual(found["long_first"]["new_tyres"], [True] * 8 + [False])
        self.assertEqual(found["long_first"]["stints"][-1], {"laps": 4, "tyres": "kept", "tyre_laps_at_end": 16.0})
        self.assertEqual(found["short_first"]["new_tyres"], [False] + [True] * 8)
        for spread in found.values():
            self.assertEqual(spread["warnings"], [])
        # Seven sets are what the even split needs: with six it says so.
        self.assertEqual(by_key(raceplan.spreads(race_laps=112, fig=fig, tyre_sets=7))["even"]["warnings"], [])
        self.assertEqual(by_key(raceplan.spreads(race_laps=112, fig=fig, tyre_sets=6))["even"]["warnings"][0],
                         "Needs 7 sets of tyres, you have 6.")

    def test_sixty_stops_are_planned_too_with_no_set_run_past_the_limit(self):
        # The most stops a race is planned with (every combination would be 2^60 of them): 545 laps
        # at nine a stint. A set lasts 28.8 laps, three stints, so 61 stints are 21 sets.
        fig = {"fuel_per_lap": 5.0, "capacity_l": 50.0, "wear_per_lap": 2.6, "fade_s_per_lap": 0.02}
        found = by_key(raceplan.spreads(race_laps=545, fig=fig, tyre_sets=25))
        self.assertEqual(set(found), {"long_first", "short_first", "even"})
        for spread in found.values():
            self.assertEqual((spread["stop_count"], sum(stint_laps(spread))), (60, 545))
            self.assertEqual((spread["tyre_sets_used"], spread["warnings"]), (21, []))
            self.assertLessEqual(max(s["tyre_laps_at_end"] for s in spread["stints"]), 27.0)
        # Twelve sets are not enough: every one of them is used, and none is run further than it must be
        # (61 stints over twelve sets: one of them does six, 54 laps on the long-first laps).
        short = by_key(raceplan.spreads(race_laps=545, fig=fig, tyre_sets=12))
        for spread in short.values():
            self.assertEqual(spread["tyre_sets_used"], 12)
            self.assertEqual(spread["warnings"], ["Needs 21 sets of tyres, you have 12.",
                                                  "A set of tyres is run below the wear limit."])
            self.assertLessEqual(max(s["tyre_laps_at_end"] for s in spread["stints"]), 54.0)

    def test_a_long_race_is_planned_too(self):
        # Thirteen stops: the tyre choice is worked out the same way however many there are.
        found = raceplan.spreads(race_laps=400, fig=WORN, tyre_sets=30)
        self.assertEqual(by_key(found)["long_first"]["stop_count"], 13)
        for spread in found:
            self.assertEqual(sum(stint_laps(spread)), 400)
            self.assertEqual(spread["warnings"], [])
            self.assertLessEqual(max(s["tyre_laps_at_end"] for s in spread["stints"]), 75.0)


class FadeTests(unittest.TestCase):
    def test_tyres_that_fade_fast_make_the_tyre_life_spread_the_quickest(self):
        # Half a second a lap for each lap on the set: 24 laps cost 144 s a stint, 16 laps 64 s, and
        # two more stops (about 65 s each) pay for themselves.
        found = raceplan.spreads(race_laps=94, fig=dict(WORN, fade_s_per_lap=0.5))
        first = found[0]
        self.assertEqual((first["key"], first["name"], first["vs_best_s"]), ("tyres", "Tyre life", 0.0))
        self.assertEqual(first["stop_count"], 5)
        self.assertEqual(stint_laps(first), [16, 16, 15, 16, 16, 15])
        self.assertEqual(first["new_tyres"], [True] * 5)
        self.assertGreater(by_key(found)["even"]["vs_best_s"], 60.0)
        self.assertGreater(by_key(found)["long_first"]["vs_best_s"], by_key(found)["even"]["vs_best_s"])

    def test_tyres_that_fade_slowly_do_not(self):
        for fade in (0.0, 0.01, 0.03, 0.1):
            with self.subTest(fade=fade):
                found = raceplan.spreads(race_laps=94, fig=dict(WORN, fade_s_per_lap=fade))
                self.assertEqual(found[0]["stop_count"], 3)                 # no stop more than the car needs
                # With the fewest stops the tyre-life stints are the even split's: listed once, as that.
                self.assertNotIn("tyres", by_key(found))
                self.assertIn("even", by_key(found))

    def test_one_more_stop_is_listed_only_when_it_comes_close(self):
        close = by_key(raceplan.spreads(race_laps=94, fig=dict(WORN, fade_s_per_lap=0.2)))
        self.assertIn("even_more", close)
        self.assertEqual((close["even_more"]["stop_count"], close["even_more"]["name"]), (4, "One more stop"))
        self.assertEqual(stint_laps(close["even_more"]), [19, 19, 19, 19, 18])
        self.assertLessEqual(close["even_more"]["vs_best_s"], raceplan.NEAR_S)
        self.assertGreater(close["even_more"]["vs_best_s"], 0.0)
        self.assertNotIn("even_more", by_key(raceplan.spreads(race_laps=94, fig=dict(WORN, fade_s_per_lap=0.03))))

    def test_the_time_on_track_is_the_fade_and_the_fuel_carried_lap_by_lap(self):
        for fig, form in ((dict(WORN, fade_s_per_lap=0.05), 0.0), (dict(WORN, fade_s_per_lap=0.2, fuel_s_per_l=0.035), 0.0),
                          (dict(GT3, wear_per_lap=1.5, cold_tyre_s=3.0), 1.0), (LITRES, 0.0)):
            for spread in raceplan.spreads(race_laps=94, fig=fig, formation_laps=form):
                with self.subTest(fig=fig, key=spread["key"]):
                    want = lap_by_lap(fig, spread, formation=form, cold=fig.get("cold_tyre_s", COLD_TYRE_S))
                    self.assertAlmostEqual(spread["track_time_s"], want, delta=0.15)
        # A race without a stop on tyres that do not fade: only the fuel, 72.9 L burning down over 20
        # laps (the start load holds the two laps more every race plan has room for).
        only = raceplan.spreads(race_laps=20, fig=dict(LITRES, fade_s_per_lap=0.0))[0]
        self.assertAlmostEqual(only["track_time_s"], FUEL_S_PER_L * (72.9 * 20 - 3.24 * 20 * 20 / 2.0), delta=0.06)

    def test_a_measured_pit_lane_already_holds_the_cold_out_lap(self):
        # The pit lane measured from the driver's own stops is the in-lap and the out-lap against
        # ordinary laps: the cold out-lap is in it, and is not counted a second time.
        entry = {"fig": {name: {"v": v, "from": "measured", "n": 9} for name, v in dict(WORN, fade_s_per_lap=0.3).items()}}
        lanes = {word: raceplan.figures(entry, lane={"v": 30.0, "from": word, "n": 2}) for word in ("measured", "history")}
        self.assertEqual([lanes[w]["pit_lane_loss_s"]["from"] for w in ("measured", "history")], ["measured", "history"])
        held, added = (by_key(raceplan.spreads(race_laps=94, fig=lanes[w]))["even"] for w in ("measured", "history"))
        self.assertEqual(held["new_tyres"], [True, True, True])
        self.assertEqual(held["pit_time_s"], added["pit_time_s"])
        self.assertAlmostEqual(added["track_time_s"] - held["track_time_s"], 3 * COLD_TYRE_S, delta=0.11)
        # Plain numbers do not say where they came from: the cold out-lap is counted.
        plain = by_key(raceplan.spreads(race_laps=94, fig=raceplan.values(lanes["measured"])))["even"]
        self.assertEqual(plain["track_time_s"], added["track_time_s"])


class WordingTests(unittest.TestCase):
    RACES = [dict(race_laps=94, fig=LITRES), dict(race_laps=94, fig=RATIO, tyre_sets=2, formation_laps=1),
             dict(race_laps=94, fig=dict(LITRES, wear_per_lap=3.0), tyre_sets=3),
             dict(race_laps=94, fig=dict(LITRES, wear_per_lap=3.2)), dict(race_laps=20, fig=LITRES),
             dict(race_laps=94, fig=dict(WORN, fade_s_per_lap=0.5)), dict(race_laps=94, fig=dict(WORN, fade_s_per_lap=0.2)),
             dict(race_laps=400, fig=WORN, tyre_sets=5), dict(race_laps=62, fig=GT3, start_energy_pct=60)]

    def texts(self):
        seen = set()
        for race in self.RACES:
            for spread in raceplan.spreads(**race):
                seen.add(spread["key"])
                yield from [spread["name"], spread["idea"]] + spread["warnings"]
        self.assertEqual(seen, set(raceplan.NAMES))            # every shape there is was looked at

    def test_no_spread_counts_on_a_yellow_a_caution_or_a_safety_car(self):
        # Le Mans Ultimate has no safety car and no working full-course yellow: no cheap stop, ever.
        for text in self.texts():
            for word in ("yellow", "caution", "safety", "fcy", "pace car", "slow zone"):
                self.assertNotIn(word, text.lower())

    def test_the_words_are_plain_and_stopping_is_never_called_pitting(self):
        for text in self.texts():
            self.assertTrue(text and text[0].isupper() and text[-1] != " ", text)
            self.assertIsNone(re.search(r"\bpit(s|ted|ting)?\b", text.lower()), text)
            self.assertIsNone(re.search(r"km/h|kph|undercut|delta|optimal|\bNone\b", text), text)

    def test_every_idea_is_one_sentence(self):
        self.assertEqual(set(raceplan.IDEAS), set(raceplan.NAMES))
        for idea in raceplan.IDEAS.values():
            self.assertTrue(idea.endswith("."))
            self.assertEqual(idea.count(". "), 0)


class FiguresTests(unittest.TestCase):
    BOOK = {"car": "GT3 car", "cls": "GT3", "runs": 2, "at": "2026-12-20",
            "fig": {"fuel_per_lap": {"v": 2.45, "n": 14, "from": "measured", "at": "2026-12-19"},
                    "tyre_change_s": {"v": 15.0, "n": 1, "from": "game", "at": None},
                    "fade_s_per_lap": {"v": 0.2, "n": 9, "from": "assumed"},
                    "capacity_l": {"v": 100.0}}}
    SEED = {"fuel_per_lap": 2.6, "energy_per_lap": 3.0, "wear_per_lap": [0.8, 0.9, 1.1, None], "lap_s": 121.3,
            "sessions": 2, "laps": 22}
    GAME = {"refuel_l_per_s": 4.0, "stationary_s": 2.0, "tyre_change_s": 12.0, "energy_pct_per_s": 2.0}

    def test_each_figure_comes_from_the_best_place_that_has_it(self):
        fig = raceplan.figures(self.BOOK, self.SEED, None, self.GAME, Assumptions(pit_lane_loss_s=29.0))
        self.assertEqual(tuple(fig), raceplan.FIGURES)
        for f in fig.values():
            self.assertEqual(set(f), {"v", "from", "n", "at"})
            self.assertIn(f["from"], raceplan.WORDS)
        # The car book before everything: measured in a data run for this car.
        self.assertEqual(fig["fuel_per_lap"], {"v": 2.45, "from": "measured", "n": 14, "at": "2026-12-19"})
        # A figure the book only read from the game says so, and has the book's date.
        self.assertEqual(fig["tyre_change_s"], {"v": 15.0, "from": "game", "n": 1, "at": "2026-12-20"})
        self.assertEqual(fig["capacity_l"], {"v": 100.0, "from": "measured", "n": None, "at": "2026-12-20"})
        # Then the game's own pit figures.
        self.assertEqual(fig["refuel_l_per_s"], {"v": 4.0, "from": "game", "n": None, "at": None})
        self.assertEqual((fig["stationary_s"]["v"], fig["energy_pct_per_s"]["v"]), (2.0, 2.0))
        # Then earlier sessions in this class: the laps they rest on, and the wheel that wears fastest.
        self.assertEqual(fig["energy_per_lap"], {"v": 3.0, "from": "history", "n": 22, "at": None})
        self.assertEqual(fig["lap_s"]["v"], 121.3)
        self.assertEqual(fig["wear_per_lap"], {"v": 1.1, "from": "history", "n": 22, "at": None})
        # Then the assumptions (one the book marks as assumed is no better than ours).
        self.assertEqual(fig["fade_s_per_lap"], {"v": raceplan.FADE_S_PER_LAP, "from": "assumed", "n": None, "at": None})
        self.assertEqual(fig["pit_lane_loss_s"], {"v": 29.0, "from": "assumed", "n": None, "at": None})
        self.assertEqual((fig["fuel_s_per_l"]["v"], fig["cold_tyre_s"]["v"]), (FUEL_S_PER_L, COLD_TYRE_S))
        self.assertEqual((fig["tyre_limit_pct"]["v"], fig["fuel_ratio_max"]["v"]), (25.0, 1.2))
        # What nothing gives is not known, and says so.
        self.assertEqual(fig["fuel_ratio_lap"], {"v": None, "from": "assumed", "n": None, "at": None})

    def test_with_nothing_seen_the_pit_figures_are_the_assumptions_and_the_car_is_not_known(self):
        fig = raceplan.figures()
        a = Assumptions()
        self.assertEqual([fig[k]["v"] for k in ("pit_lane_loss_s", "stationary_s", "refuel_l_per_s", "energy_pct_per_s",
                                                "tyre_change_s")],
                         [a.pit_lane_loss_s, a.stationary_s, a.refuel_l_per_s, a.energy_pct_per_s, a.tyre_change_s])
        for name in ("lap_s", "fuel_per_lap", "energy_per_lap", "fuel_ratio_lap", "capacity_l", "wear_per_lap"):
            self.assertEqual(fig[name], {"v": None, "from": "assumed", "n": None, "at": None})
        self.assertEqual(raceplan.spreads(race_laps=94, fig=fig), [])      # no burn figure: nothing to plan on

    def test_assumptions_that_are_not_assumptions_are_taken_as_none_given(self):
        plain = raceplan.figures()
        for odd in ("x", 5, 2.5, True, [29.0], {"pit_lane_loss_s": 29.0}, object(), Assumptions, mock.Mock(pit_lane_loss_s=29.0)):
            with self.subTest(odd=odd):
                self.assertEqual(raceplan.figures(assume=odd), plain)
                self.assertEqual(raceplan.figures(self.BOOK, self.SEED, None, self.GAME, odd),
                                 raceplan.figures(self.BOOK, self.SEED, None, self.GAME))
        self.assertEqual(plain["pit_lane_loss_s"], {"v": Assumptions().pit_lane_loss_s, "from": "assumed", "n": None, "at": None})
        # A real one is used, and a figure in it that is no figure is the assumption as it comes.
        own = raceplan.figures(assume=Assumptions(pit_lane_loss_s=29.0, tyre_change_s="slow", refuel_l_per_s=-1.0,
                                                  stationary_s=float("nan")))
        self.assertEqual(own["pit_lane_loss_s"]["v"], 29.0)
        for name in ("tyre_change_s", "refuel_l_per_s", "stationary_s", "energy_pct_per_s"):
            self.assertEqual(own[name], plain[name])
        self.assertEqual(len(raceplan.spreads(race_laps=94, fig=raceplan.values(dict(raceplan.figures(assume="x"), **{
            k: {"v": v} for k, v in LITRES.items()})))), 3)

    def test_a_value_typed_on_the_page_comes_first(self):
        fig = raceplan.figures(self.BOOK, self.SEED, None, self.GAME, typed={"fuel_per_lap": 2.5, "lap_s": 119.0})
        self.assertEqual(fig["fuel_per_lap"], {"v": 2.5, "from": "typed", "n": None, "at": None})
        self.assertEqual(fig["lap_s"]["from"], "typed")
        self.assertEqual(fig["energy_per_lap"]["from"], "history")

    def test_a_value_that_is_not_a_figure_is_passed_over(self):
        book = {"fig": {"fuel_per_lap": {"v": -2.0, "from": "measured"}, "capacity_l": {"v": "100"},
                        "tyre_change_s": {"v": float("nan")}, "lap_s": "fast", "wear_per_lap": {"v": True}}}
        fig = raceplan.figures(book, self.SEED, None, {"tyre_change_s": 9999, "refuel_l_per_s": None},
                               typed={"fuel_per_lap": "2.5", "energy_per_lap": 0})
        self.assertEqual((fig["fuel_per_lap"]["v"], fig["fuel_per_lap"]["from"]), (2.6, "history"))
        self.assertEqual(fig["capacity_l"]["v"], None)
        self.assertEqual((fig["tyre_change_s"]["v"], fig["tyre_change_s"]["from"]), (18.0, "assumed"))
        self.assertEqual((fig["energy_per_lap"]["v"], fig["wear_per_lap"]["v"]), (3.0, 1.1))
        for junk in ("x", 7, [1], {"fig": 3}, {"fig": {"lap_s": 3}}):
            self.assertEqual(raceplan.figures(junk, junk, junk, junk)["lap_s"]["v"], None)

    def test_a_whole_number_too_large_to_be_a_figure_is_passed_over_and_never_an_error(self):
        huge = 10 ** 400                                     # (too large for a float: a damaged file can hold one)
        book = {"fig": {"fuel_per_lap": {"v": huge, "from": "measured"}, "capacity_l": {"v": -huge}}}
        fig = raceplan.figures(book, dict(self.SEED, lap_s=huge, wear_per_lap=[huge, 0.9]), huge, {"tyre_change_s": huge},
                               typed={"lap_s": huge, "energy_per_lap": huge})
        self.assertEqual((fig["fuel_per_lap"]["v"], fig["fuel_per_lap"]["from"]), (2.6, "history"))
        self.assertEqual((fig["lap_s"]["v"], fig["capacity_l"]["v"], fig["wear_per_lap"]["v"]), (None, None, 0.9))
        self.assertEqual([fig[k]["from"] for k in ("tyre_change_s", "pit_lane_loss_s", "energy_per_lap")],
                         ["assumed", "assumed", "history"])
        self.assertEqual(raceplan.figures(lane={"v": huge, "from": "measured"})["pit_lane_loss_s"]["from"], "assumed")
        got = raceplan.values({"fuel_per_lap": huge, "capacity_l": {"v": huge}, "lap_s": 100})
        self.assertEqual({k: v for k, v in got.items() if v is not None}, {"lap_s": 100.0})
        # The spreads take it as a figure not given, and a race of that many laps is no race.
        plain = raceplan.spreads(race_laps=94, fig=LITRES)
        self.assertEqual(raceplan.spreads(race_laps=94, fig=dict(LITRES, wear_per_lap=huge, lap_s=huge)), plain)
        self.assertEqual(raceplan.spreads(race_laps=94, fig=LITRES, formation_laps=huge, start_energy_pct=huge,
                                          margin_laps=huge), plain)
        self.assertEqual(raceplan.spreads(race_laps=huge, fig=LITRES), [])
        self.assertIsNone(raceplan.respread("even", fig=LITRES, current_lap=huge, lap_frac=0.3, laps_to_finish=54.7,
                                            fuel_l=60.0))

    def test_the_pit_lane_is_the_drivers_own_stops_then_the_results_files_then_assumed(self):
        lanes = LaneBook()                                   # no file: nothing is read or written
        self.assertIsNone(raceplan.lane_figure(lanes, "GT3"))
        self.assertIsNone(raceplan.lane_figure(None, "GT3"))
        for s in (31.0, 31.4, 30.8):
            lanes.add_field("GT3", "results", s, "ai", save=False)
        self.assertEqual(raceplan.lane_figure(lanes, "GT3"), {"v": 31.0, "from": "history", "n": 3, "at": None})
        lanes.by_class["GT3"]["loss_s"] = [29.6, 30.0]
        own = raceplan.lane_figure(lanes, "GT3")
        self.assertEqual(own, {"v": 29.8, "from": "measured", "n": 2, "at": None})
        self.assertEqual(raceplan.figures(lane=own)["pit_lane_loss_s"], own)
        self.assertEqual(raceplan.figures(lane=29.8)["pit_lane_loss_s"]["from"], "measured")
        # A figure the game itself sends comes before the driver's own stops, as in the race.
        self.assertEqual(raceplan.figures(lane=own, stand={"pit_lane_loss_s": 27.0})["pit_lane_loss_s"]["from"], "game")
        self.assertIsNone(raceplan.lane_figure(object(), "GT3"))

    def test_the_figures_are_what_the_spreads_are_worked_on(self):
        fig = raceplan.figures(self.BOOK, self.SEED, None, self.GAME)
        self.assertEqual(raceplan.values(fig)["fuel_per_lap"], 2.45)
        self.assertEqual(raceplan.values({"fuel_per_lap": 2.45, "lap_s": "x", "capacity_l": 9999})["capacity_l"], None)
        found = raceplan.spreads(race_laps=62, fig=fig)
        self.assertTrue(found)
        self.assertEqual(found, raceplan.spreads(race_laps=62, fig=raceplan.values(fig)))
        # The game's tyre change time (15 s in the book) is in the stops: a stop with new tyres against one without.
        # (Long first: with room for two laps more at the finish, 62 laps on this load are 32 and 30
        # whatever the shape, listed once. It was the even split, 31 and 31.)
        slow, fast = (by_key(raceplan.spreads(race_laps=62, fig=dict(raceplan.values(fig), tyre_change_s=s)))["long_first"]
                      for s in (15.0, 1.0))
        self.assertEqual(slow, by_key(found)["long_first"])
        self.assertTrue(slow["new_tyres"][0] and fast["new_tyres"][0])
        self.assertEqual(slow["stops"][0]["est_stop_s"] - fast["stops"][0]["est_stop_s"], 14)


class RespreadTests(unittest.TestCase):
    # Lap 40, a third of the way round, 60 L in the car (18.5 laps) and 54.7 laps to the finish.
    NOW = dict(current_lap=40, lap_frac=0.3, laps_to_finish=54.7, fuel_l=60.0)

    def plan(self, got, fig=LITRES, **more):
        return fixed_plan(stop_laps=got["stop_laps"], new_tyres=got["new_tyres"], fuel_per_lap=fig["fuel_per_lap"],
                          capacity_l=fig["capacity_l"], **dict(self.NOW, **more))

    def test_the_same_shape_is_spread_again_over_what_is_left_of_the_race(self):
        # The finish is the end of lap 94. 18.5 laps in the car, 18.8 from the line: lap 57 is reached
        # with the reserve and the slack in hand (and 0.37 of a lap more), lap 58 not at all. The stint
        # to the finish keeps room for two laps more (EXTRA_LAPS): 28 laps at the most, not 30.
        want = {"long_first": [57, 87],          # as far as the car goes now, a full stint, then 7 laps
                "short_first": [41, 66],         # the last stint as long as it may be, and a lap's notice of the first stop
                "even": [57, 75]}                # 18, 18 and 19 times past the pits (it was 18, 19, 18)
        for shape, laps in want.items():
            with self.subTest(shape=shape):
                got = raceplan.respread(shape, fig=LITRES, **self.NOW)
                self.assertEqual((got["shape"], got["stop_laps"]), (shape, laps))
                self.assertEqual(len(got["new_tyres"]), 2)
                plan = self.plan(got)
                self.assertEqual([s["lap"] for s in plan["stops"]], laps)       # the race's own sums take it
        # 3 L is not enough for another lap: then the short stint does end on the lap the car is on.
        low = raceplan.respread("short_first", fig=LITRES, **dict(self.NOW, fuel_l=3.0))
        self.assertEqual(low["stop_laps"], [40, 66])
        self.assertEqual(raceplan.respread("long_first", fig=LITRES, **dict(self.NOW, fuel_l=3.0))["stop_laps"], [40, 70])

    def test_a_thirstier_race_gets_the_stop_it_now_needs(self):
        # Planned long first, the stops at laps 60 and 90 still ahead. At 5 L a lap a tank is 20 laps:
        # the plan no longer fits, and what is left of the race takes three stops. The 60 L in the
        # car are 12 laps, 12.3 from the line: lap 50 with the reserve and the slack (lap 51 would
        # be reached with 0.3 of a lap in hand: the reserve and half the slack). Then 19 laps a
        # stint: 20 less the reserve and the slack.
        thirsty = dict(LITRES, fuel_per_lap=5.0)
        self.assertIsNone(self.plan({"stop_laps": [60, 90], "new_tyres": [None, None]}, fig=thirsty))
        got = raceplan.respread("long_first", fig=thirsty, **self.NOW)
        self.assertEqual(got["stop_laps"], [50, 69, 88])
        self.assertIsNotNone(self.plan(got, fig=thirsty))

    def test_the_laps_on_the_tyres_now_and_the_sets_left_count(self):
        fig = dict(LITRES, wear_per_lap=3.0)                 # a set lasts 25 laps
        fresh = raceplan.respread("tyres", fig=fig, **self.NOW, tyre_laps=9.3)
        self.assertEqual(fresh, {"shape": "tyres", "stop_laps": [54, 74], "new_tyres": [True, True]})
        # 24 laps on the set already: it is changed the next time past the pits.
        old = raceplan.respread("tyres", fig=fig, **self.NOW, tyre_laps=24.0)
        self.assertEqual((old["stop_laps"][0], old["new_tyres"][0]), (40, True))
        self.assertFalse(self.plan(old, tyre_tread=100.0 - 24.0 * 3.0, tyre_rate=3.0)["tyre_risk"])
        none_left = raceplan.respread("even", fig=fig, **self.NOW, tyre_laps=9.3, tyre_sets_left=0)
        self.assertEqual(none_left["new_tyres"], [False, False])
        one_left = raceplan.respread("even", fig=fig, **self.NOW, tyre_laps=9.3, tyre_sets_left=1)
        self.assertEqual(sum(one_left["new_tyres"]), 1)

    def test_a_car_with_virtual_energy_is_spread_on_whichever_runs_out_first(self):
        now = dict(current_lap=40, lap_frac=0.3, laps_to_finish=54.7, fuel_l=80.0, energy_pct=40.0)
        got = raceplan.respread("long_first", fig=RATIO, **now)          # 40% is 12.3 laps: lap 51
        self.assertEqual(got["stop_laps"], [51, 81])
        self.assertIsNotNone(fixed_plan(stop_laps=got["stop_laps"], new_tyres=got["new_tyres"], fuel_per_lap=2.87,
                                        capacity_l=110.0, energy_per_lap=3.24, fuel_ratio_lap=0.89, **now))
        self.assertIsNone(raceplan.respread("long_first", fig=RATIO, **dict(now, energy_pct=None)))

    def test_the_other_shapes_are_spread_again_too(self):
        # A race planned without a stop that no longer reaches the finish gets the stop it needs.
        got = raceplan.respread("no_stop", fig=LITRES, current_lap=5, lap_frac=0.0, laps_to_finish=20.0, fuel_l=40.0)
        self.assertEqual(got, {"shape": "no_stop", "stop_laps": [14], "new_tyres": [False]})     # 10 laps and 10
        # And one that still does has none.
        self.assertEqual(raceplan.respread("no_stop", fig=LITRES, current_lap=5, lap_frac=0.0, laps_to_finish=10.0,
                                           fuel_l=40.0)["stop_laps"], [])
        # One more stop than needed, while there is room for it.
        self.assertEqual(raceplan.respread("even_more", fig=LITRES, **self.NOW)["stop_laps"], [53, 67, 81])
        self.assertEqual(raceplan.respread("even", fig=LITRES, **self.NOW)["stop_laps"], [57, 75])

    def test_nothing_to_spread_is_none_and_never_an_error(self):
        self.assertIsNone(raceplan.respread("sideways", fig=LITRES, **self.NOW))
        self.assertIsNone(raceplan.respread("even", fig={}, **self.NOW))
        self.assertIsNone(raceplan.respread("even", fig=None, **self.NOW))
        # 0.2 L: the car does not reach the pits at the end of this lap.
        self.assertIsNone(raceplan.respread("even", fig=LITRES, **dict(self.NOW, fuel_l=0.2)))
        for bad in ({"current_lap": None}, {"current_lap": 0}, {"lap_frac": 1.5}, {"laps_to_finish": None},
                    {"laps_to_finish": "many"}, {"fuel_l": None}, {"fuel_l": -1.0}, {"laps_to_finish": float("nan")}):
            with self.subTest(bad=bad):
                self.assertIsNone(raceplan.respread("even", fig=LITRES, **dict(self.NOW, **bad)))


class SlackTests(unittest.TestCase):
    """No spread plans a stint to the very edge of its load: a burn figure that moves a little from
    lap to lap must not knock the plan over."""

    def test_the_longest_stint_is_a_full_load_less_the_reserve_and_the_slack(self):
        self.assertEqual(SLACK, 0.3)
        # A 100 L tank and 94 laps. At 3.24 L a lap a load is 30.86 laps: 30 to a stop, 30 to the finish.
        # At 3.27 it is 30.58 laps: 30 to a stop still (30.13 with the reserve and the slack off it),
        # 29 to the finish (29.78 with the margin and the slack off it). At 3.29 it is 30.40 laps: 29 to
        # a stop (29.95), where the reserve alone would allow 30. The stint to the finish keeps room for
        # the two laps more every race plan allows (EXTRA_LAPS): 28, 27 and 27 laps, which short first
        # shows. (It was 30, 29 and 29 before that room was kept.)
        want = {3.24: ([30, 30, 30, 4], [6, 30, 30, 28]), 3.27: ([30, 30, 30, 4], [7, 30, 30, 27]),
                3.29: ([29, 29, 29, 7], [9, 29, 29, 27])}
        for burn, (long_first, short_first) in want.items():
            with self.subTest(burn=burn):
                found = by_key(raceplan.spreads(race_laps=94, fig={"fuel_per_lap": burn, "capacity_l": 100.0}))
                self.assertEqual(stint_laps(found["long_first"]), long_first)
                self.assertEqual(stint_laps(found["short_first"]), short_first)
        # The race's own sums would take the 30 laps at 3.29: it is the spread that keeps clear of them.
        self.assertIsNotNone(fixed_plan(stop_laps=[30, 60, 90], current_lap=1, lap_frac=0.0, laps_to_finish=94.0,
                                        fuel_l=100.0, fuel_per_lap=3.29, capacity_l=100.0))

    def test_every_stint_of_every_spread_is_the_slack_inside_its_load(self):
        rng = random.Random(20261221)
        seen = at_the_most = slack_counted = 0
        for case in range(400):
            kind, fig = random_car(rng)
            fpl, epl, full = fig["fuel_per_lap"], fig.get("energy_per_lap"), full_load(fig)
            form, margin, timed = rng.choice([0.0, 0.0, 1.0, 2.0]), rng.choice([0.5, 0.5, 0.0, 1.0]), case % 2 == 1
            given = rng.choice([None, None, None, rng.randint(40, 100)]) if epl else None
            total = max(1, int(full * rng.uniform(0.6, 7.5)))
            most = math.floor(full - RESERVE_LAPS - SLACK + 1e-9)      # the longest stint to a stop
            slack_counted += most < math.floor(full - RESERVE_LAPS + 1e-9)
            for spread in raceplan.spreads(race_laps=total, fig=fig, formation_laps=form, margin_laps=margin, timed=timed,
                                           start_energy_pct=given):
                with self.subTest(case=case, kind=kind, fig=fig, total=total, form=form, margin=margin, timed=timed,
                                  given=given, key=spread["key"]):
                    seen += 1
                    laps, start = stint_laps(spread), spread["start"]
                    self.assertEqual(sum(laps), total)
                    # The first stint is on a full load with the formation laps off it, or on the
                    # load the driver gave (energy x ratio litres, or the litres beside the energy).
                    first = full
                    if given is not None:
                        fuel = start["fuel_l"] if start["fuel_ratio"] is None else \
                            min(fig["capacity_l"], start["energy_pct"] * start["fuel_ratio"])
                        first = min(fuel / fpl, start["energy_pct"] / epl)
                    # (The room for EXTRA_LAPS more at the finish, timed or not: every race is.)
                    to_finish = full - margin - SLACK - raceplan.EXTRA_LAPS
                    if len(laps) == 1:
                        self.assertLessEqual(laps[0] + form, first - margin - SLACK - raceplan.EXTRA_LAPS + 1e-9)
                        continue
                    self.assertLessEqual(laps[0] + form, first - RESERVE_LAPS - SLACK + 1e-9)
                    for n in laps[1:-1]:
                        self.assertLessEqual(n, full - RESERVE_LAPS - SLACK + 1e-9)
                    self.assertLessEqual(laps[-1], to_finish + 1e-9)
                    at_the_most += spread["key"] == "long_first" and len(laps) > 2 and laps[1] == most
        self.assertGreater(seen, 900)
        self.assertGreater(at_the_most, 150)                 # the full stints are as long as that allows
        self.assertGreater(slack_counted, 80)                # and in many of the cars the slack costs a lap

    def test_the_start_load_keeps_the_slack_however_small_the_margin_asked_for(self):
        # The first stint is planned on the load the car starts with: sized for that stint, with the
        # reserve and the margin. With a margin under the slack it used to be planned inside the
        # slack every other stint keeps (0.15 of a lap in hand at margin 0).
        rng = random.Random(20261222)
        seen = 0
        for case in range(300):
            kind, fig = random_car(rng)
            form, margin, timed = rng.choice([0.0, 1.0]), rng.choice([0.0, 0.1, 0.25]), case % 2 == 1
            total = max(1, int(full_load(fig) * rng.uniform(1.2, 5.0)))
            for spread in raceplan.spreads(race_laps=total, fig=fig, formation_laps=form, margin_laps=margin,
                                           timed=timed):
                if not spread["stops"]:
                    continue
                with self.subTest(case=case, kind=kind, fig=fig, total=total, form=form, margin=margin,
                                  key=spread["key"]):
                    seen += 1
                    first, _ = in_hand(fig, spread, form)
                    self.assertGreaterEqual(first[0], RESERVE_LAPS + SLACK - 1e-6)
        self.assertGreater(seen, 400)

    def test_no_spread_stops_before_the_end_of_lap_three(self):
        # Short first used to be a stint of a lap or two on a start load of two laps: a stop on lap 1
        # is called before there is a lap of figures. 61 laps on a 30.9 lap load: 1, 30 and 30 it was.
        # (Then 3, 28 and 30; the stint to the finish now keeps room for two laps more: 3, 30, 28.)
        found = by_key(raceplan.spreads(race_laps=61, fig=LITRES))
        self.assertEqual(stint_laps(found["short_first"]), [3, 30, 28])
        self.assertEqual(found["short_first"]["start"]["fuel_l"], 11.9)        # 3 laps, the reserve and the margin
        self.assertEqual(raceplan.SHORT_FIRST_LAPS, 3)
        rng = random.Random(20261223)
        listed = Counter()
        for case in range(240):
            kind, fig = random_car(rng)
            total = max(2, int(full_load(fig) * rng.uniform(1.0, 4.0)))
            for spread in raceplan.spreads(race_laps=total, fig=fig, timed=case % 2 == 1):
                listed[spread["key"]] += 1
                if spread["stops"]:
                    with self.subTest(case=case, kind=kind, fig=fig, total=total, key=spread["key"]):
                        self.assertGreaterEqual(spread["stop_laps"][0], raceplan.SHORT_FIRST_LAPS)
        self.assertGreater(listed["short_first"], 150)          # the shape is still listed, not dropped

    def test_a_burn_figure_a_little_up_does_not_knock_a_spread_over(self):
        # The case that was found: 34 laps at 7.40% of energy a lap, a load of 13.51 laps. The burn
        # figure read 7.42 a lap later (13.48 laps a load) and the plan was thrown over.
        fig = {"fuel_per_lap": 5.5, "capacity_l": 100.0, "energy_per_lap": 7.4}
        # (Short first was 9, 13 and 12 before every plan kept room for two laps more at the finish.)
        found = by_key(raceplan.spreads(race_laps=34, fig=fig))
        self.assertEqual(stint_laps(found["short_first"]), [11, 13, 10])
        self.assertEqual(stint_laps(found["long_first"]), [13, 13, 8])
        for key, spread in found.items():
            for burn in (7.4, 7.42, 7.45, 7.5):
                with self.subTest(key=key, burn=burn):
                    plan = from_the_start(dict(fig, energy_per_lap=burn), spread, 34)
                    self.assertEqual([s["lap"] for s in plan["stops"]], spread["stop_laps"])
        # Laid out to the edge it was 8 laps and two of 13: the 13 laps to the finish with the margin
        # are 13.5, inside 13.51 and outside 13.48.
        edge = {"stop_laps": [8, 21], "new_tyres": [False, False],
                "start": {"energy_pct": 65, "fuel_ratio": None, "fuel_l": 47.6}}
        self.assertIsNotNone(from_the_start(fig, edge, 34))
        self.assertIsNone(from_the_start(dict(fig, energy_per_lap=7.42), edge, 34))

    def test_a_burn_half_the_slack_higher_over_a_load_still_fits_every_spread(self):
        rng = random.Random(77)
        seen = 0
        for case in range(300):
            kind, fig = random_car(rng)
            full = full_load(fig)
            total, form = int(full * rng.uniform(1.2, 6.5)), rng.choice([0.0, 1.0])
            up = 1.0 + 0.5 * SLACK / full                    # 0.15 of a lap less far on a full load
            thirsty = dict(fig, fuel_per_lap=fig["fuel_per_lap"] * up)
            if "energy_per_lap" in fig:
                thirsty["energy_per_lap"] = fig["energy_per_lap"] * up
            for spread in raceplan.spreads(race_laps=total, fig=fig, formation_laps=form):
                with self.subTest(case=case, kind=kind, fig=fig, total=total, form=form, key=spread["key"]):
                    seen += 1
                    plan = from_the_start(thirsty, spread, total, form)
                    self.assertIsNotNone(plan)
                    self.assertEqual([s["lap"] for s in plan["stops"]], spread["stop_laps"])
        self.assertGreater(seen, 700)


class ExtraLapsTests(unittest.TestCase):
    """Races are only ever timed, and a race can run up to two laps longer than it was planned at
    (the pace, the stops and the leader all move it): every spread fits the race as given and the
    race up to EXTRA_LAPS laps longer, its last stint taking them, whether the race was given in laps
    or in minutes. (Before this, only a race given in minutes had room, for one lap.)"""

    def test_every_race_leaves_the_last_stint_room_for_two_laps_more(self):
        self.assertEqual(raceplan.EXTRA_LAPS, 2)
        found = by_key(raceplan.spreads(race_laps=94, fig=LITRES))
        self.assertEqual(stint_laps(found["short_first"]), [6, 30, 30, 28])       # 30 to the finish if it is 96 laps
        self.assertEqual(stint_laps(found["long_first"]), [30, 30, 30, 4])        # (six then: room enough as it is)
        self.assertEqual(stint_laps(found["even"]), [24, 23, 24, 23])
        for key, spread in found.items():
            for laps in (94, 95, 96):
                with self.subTest(key=key, laps=laps):
                    plan = from_the_start(LITRES, spread, laps)
                    self.assertEqual([s["lap"] for s in plan["stops"]], spread["stop_laps"])
        # Three laps more is past the room: 31 laps to the finish on a 30.86-lap load.
        self.assertIsNone(from_the_start(LITRES, found["short_first"], 97))
        # The plan short first used to be (four laps, then three full stints) had no room at all.
        old = {"stop_laps": [4, 34, 64], "new_tyres": [False] * 3, "start": {"fuel_l": 15.1, "fuel_ratio": None}}
        self.assertIsNotNone(from_the_start(LITRES, old, 94))
        self.assertIsNone(from_the_start(LITRES, old, 95))
        # Given in laps or in minutes, the same: `timed` is kept for the callers, and changes nothing.
        for odd in (True, False, None, 0, 1, "yes", [True]):
            self.assertEqual(raceplan.spreads(race_laps=94, fig=LITRES, timed=odd), raceplan.spreads(race_laps=94, fig=LITRES))

    def test_the_race_planned_at_34_laps_that_ran_to_36(self):
        # The fault this room is for: a race planned at 34 laps ran to 36, and the plan short first
        # had (stops at laps 9 and 22, 9, 13 and 12 laps) was spread again with a short stop early:
        # "Plan changed. Box lap 4." At 7.40% a lap a load is 13.51 laps; 12 laps to the finish of a
        # 34-lap race is 14 in a 36-lap one, past a load.
        fig = {"fuel_per_lap": 5.5, "capacity_l": 100.0, "energy_per_lap": 7.4}
        old = {"stop_laps": [9, 22], "new_tyres": [False, False],
               "start": {"energy_pct": 72, "fuel_ratio": None, "fuel_l": 53.1}}
        self.assertIsNotNone(from_the_start(fig, old, 34))
        self.assertIsNone(from_the_start(fig, old, 36))
        self.assertIsNone(from_the_start(dict(fig, energy_per_lap=7.42), old, 35))
        found = by_key(raceplan.spreads(race_laps=34, fig=fig))
        self.assertEqual((found["short_first"]["stop_laps"], stint_laps(found["short_first"])), ([11, 24], [11, 13, 10]))
        self.assertEqual((found["long_first"]["stop_laps"], found["even"]["stop_laps"]), ([13, 26], [12, 24]))
        for key, spread in found.items():
            for laps in (34, 35, 36):
                for burn in (7.4, 7.42, 7.45, 7.5):
                    with self.subTest(key=key, laps=laps, burn=burn):
                        plan = from_the_start(dict(fig, energy_per_lap=burn), spread, laps)
                        self.assertEqual([s["lap"] for s in plan["stops"]], spread["stop_laps"])

    def test_every_spread_is_taken_at_its_length_and_up_to_two_laps_longer(self):
        rng = random.Random(20261222)
        seen = moved = no_stop = 0
        for case in range(400):
            kind, fig = random_car(rng, wear=case % 3 == 0)
            full = full_load(fig)
            total = max(2, int(full * rng.uniform(0.5, 7.5)))
            form, margin = rng.choice([0.0, 0.0, 1.0, 2.0]), rng.choice([0.5, 0.5, 0.0, 1.0])
            sets = rng.choice([None, None, rng.randint(1, 6)])
            kw = dict(race_laps=total, fig=fig, formation_laps=form, margin_laps=margin, tyre_sets=sets)
            found = raceplan.spreads(timed=case % 2 == 0, **kw)
            with mock.patch.object(raceplan, "EXTRA_LAPS", 0):             # as a race given in laps was planned
                moved += [s["stop_laps"] for s in found] != [s["stop_laps"] for s in raceplan.spreads(**kw)]
            for spread in found:
                seen += 1
                no_stop += not spread["stop_laps"]
                for laps in range(total, total + raceplan.EXTRA_LAPS + 1):
                    with self.subTest(case=case, kind=kind, fig=fig, form=form, margin=margin, sets=sets, key=spread["key"],
                                      stops=spread["stop_laps"], laps=laps):
                        plan = from_the_start(fig, spread, laps, form, margin_laps=margin,
                                              tyre_sets_left=None if sets is None else sets - 1)
                        self.assertIsNotNone(plan)
                        self.assertEqual([s["lap"] for s in plan["stops"]], spread["stop_laps"])
                        self.assertEqual([bool(s["new_tyres"]) for s in plan["stops"]], spread["new_tyres"])
        self.assertGreater(seen, 900)
        self.assertGreater(moved, 60)                        # the room moved the stops of many of them
        self.assertGreater(no_stop, 10)                      # and races without a stop were looked at too

    def test_only_the_last_stint_carries_the_laps_more(self):
        # The stints that end at a stop, and their fills, are sized for the stint to the next stop:
        # the room for two laps more is in the stint to the finish alone. The start load of a race
        # with a stop holds the first stint (the reserve and the margin in hand, and no more), and
        # the fills worked out for the race as given are as heavy as ever.
        for car, fig in CARS.items():
            for spread in raceplan.spreads(race_laps=94, fig=fig):
                with self.subTest(car=car, key=spread["key"]):
                    at_stops, at_finish = in_hand(fig, spread)
                    self.assertLessEqual(max(at_stops), RESERVE_LAPS + MARGIN + 0.35)
                    # The last fill as listed is for the race as given (in the race it is worked out
                    # on the length the race then reads): the margin and the finish margin, no more.
                    self.assertLessEqual(at_finish, MARGIN + FINISH + 0.2)
        # Without a stop the start load is the whole race: it holds the two laps more, and the margin.
        only = raceplan.spreads(race_laps=20, fig=LITRES)[0]
        self.assertEqual(only["start"]["fuel_l"], 72.9)                 # 22.5 x 3.24

    def test_the_tyres_are_chosen_for_the_race_two_laps_longer(self):
        # A 110 L tank at 3.24 L a lap, and tyres that wear 1.25% a lap and do not fade: a set is at
        # the 25% limit after 60 laps exactly, and a change only costs time. A race of 58 laps with one
        # stop keeps its set: 60 laps if it runs two long. A race of 59 laps could be 61: the stop
        # fits a new set. (A lap race of 60 laps used to keep its set, a timed one to change it.)
        fig = {"fuel_per_lap": 3.24, "capacity_l": 110.0, "wear_per_lap": 1.25, "fade_s_per_lap": 0.0}
        kept, changed = raceplan.spreads(race_laps=58, fig=fig), raceplan.spreads(race_laps=59, fig=fig)
        self.assertEqual((len(kept), len(changed)), (3, 3))
        for spread in kept:
            self.assertEqual((spread["new_tyres"], spread["warnings"]), ([False], []))
            self.assertFalse(from_the_start(fig, spread, 60)["tyre_risk"])
        for spread in changed:
            self.assertEqual((spread["new_tyres"], spread["warnings"]), ([True], []))
            self.assertFalse(from_the_start(fig, spread, 61)["tyre_risk"])
            self.assertTrue(from_the_start(fig, dict(spread, new_tyres=[False]), 61)["tyre_risk"])


class RespreadRulesTests(unittest.TestCase):
    """What the engineer counts on when it spreads a plan again in the race: the slack, the race up
    to two laps longer, a splash stop made late, the driver's own tyre choices, and never a stop too many."""

    # Lap 40, a third of the way round, 60 L in the car and 54.7 laps to the finish (see RespreadTests).
    NOW = dict(current_lap=40, lap_frac=0.3, laps_to_finish=54.7, fuel_l=60.0)
    # Lap 80, a third of the way round, 14.7 laps to the finish at the end of lap 94.
    LATE = dict(current_lap=80, lap_frac=0.3, laps_to_finish=14.7)

    def test_with_no_planned_stop_left_the_stop_that_is_added_goes_as_late_as_the_car_can_go(self):
        for shape in raceplan.NAMES:
            with self.subTest(shape=shape):
                # 40 L is 12.35 laps: not the 14.7 to the finish. The end of lap 91 is 11.7 laps away,
                # the end of lap 92 out of reach: every shape adds its stop on lap 91.
                got = raceplan.respread(shape, fig=LITRES, fuel_l=40.0, keep_tyres=[], **self.LATE)
                self.assertEqual(got, {"shape": shape, "stop_laps": [91], "new_tyres": [False]})
                self.assertIsNotNone(fixed_plan(stop_laps=[91], fuel_l=40.0, fuel_per_lap=3.24, capacity_l=100.0, **self.LATE))
                # 38.6 L is 11.91 laps: lap 91 is reached with the reserve, but not with the slack too.
                tight = raceplan.respread(shape, fig=LITRES, fuel_l=38.6, keep_tyres=[], **self.LATE)
                self.assertEqual(tight["stop_laps"], [90])
                # 3 L is not another lap: then it is this lap, because it must be.
                self.assertEqual(raceplan.respread(shape, fig=LITRES, fuel_l=3.0, keep_tyres=[], **self.LATE)["stop_laps"], [80])
                # 51 L is 15.74 laps, the finish with the margin and the slack: no stop is added.
                self.assertEqual(raceplan.respread(shape, fig=LITRES, fuel_l=51.0, keep_tyres=[], **self.LATE)["stop_laps"], [])
                # More than one stop to add (9 L a lap: 4.4 laps in the car, 11.1 in a tank): each as
                # late as the car can go, lap 83 and then ten laps on.
                gone = raceplan.respread(shape, fig=dict(LITRES, fuel_per_lap=9.0), fuel_l=40.0, keep_tyres=[], **self.LATE)
                self.assertEqual(gone["stop_laps"], [83, 93])
        # With a planned stop still to make, or the plan not given, the shape places the stop.
        late = dict(self.LATE, fuel_l=40.0)
        self.assertEqual(raceplan.respread("short_first", fig=LITRES, **late)["stop_laps"], [81])
        self.assertEqual(raceplan.respread("short_first", fig=LITRES, keep_tyres=[False], **late)["stop_laps"], [81])
        self.assertEqual(raceplan.respread("even", fig=LITRES, keep_tyres=[None], **late)["stop_laps"], [87])

    def test_the_drivers_own_tyre_choices_are_kept_when_the_stops_are_as_many_and_the_choices_are_safe(self):
        # 1% a lap: a set lasts 75 laps and this one has done 9.3. Two stops, at laps 57 and 87, and
        # 54.7 laps to go: every choice keeps every set above the limit.
        fig = dict(LITRES, wear_per_lap=1.0)

        def tyres(keep, fig=fig, **more):
            got = raceplan.respread("long_first", fig=fig, **self.NOW, tyre_laps=9.3, keep_tyres=keep, **more)
            self.assertEqual(got["stop_laps"], [57, 87])
            return got["new_tyres"]

        self.assertEqual(tyres(None), [True, False])                    # chosen here: the quickest
        for own in ([False, True], [False, False], [True, True], [True, False]):
            self.assertEqual(tyres(own), own)
            self.assertEqual(tyres(tuple(own)), own)
        # An entry that is None is no choice: that stop is chosen here, the other kept.
        self.assertEqual(tyres([None, True]), [True, True])
        self.assertEqual(tyres([True, None]), [True, False])
        self.assertEqual(tyres([None, None]), tyres(None))
        # Not safe on the wear: at 3% a lap a set lasts 25 laps, and each stop needs a new one.
        fast = dict(LITRES, wear_per_lap=3.0)
        for own in ([False, False], [True, False], [False, True]):
            self.assertEqual(tyres(own, fig=fast), [True, True])
        # More new sets than are left: chosen afresh, within them.
        self.assertEqual(tyres([True, True], tyre_sets_left=1), [True, False])
        self.assertEqual(tyres([False, True], tyre_sets_left=1), [False, True])      # (one set: kept)
        self.assertEqual(tyres([True, True], tyre_sets_left=0), [False, False])
        # Another number of stops than the plan had: chosen afresh.
        self.assertEqual(tyres([False]), [True, False])
        self.assertEqual(tyres([False, False, True]), [True, False])
        # What is not a list is no plan given.
        for odd in ("no", 5, {"a": 1}):
            self.assertEqual(tyres(odd), [True, False])

    def test_a_shape_with_stops_of_its_own_keeps_them_only_while_the_plan_still_has_them(self):
        def stops(shape, planned, fig=LITRES, **more):
            keep = None if planned is None else [None] * planned
            return raceplan.respread(shape, fig=fig, **self.NOW, keep_tyres=keep, **more)["stop_laps"]

        # The race needs two more stops. One more stop: three, while the plan has three or more left.
        # (Stints of 18, 18 and 19, where they were 18, 19 and 18: the even split shares the laps from
        # the stint that may be the shortest, and the last one's limit is two laps lower now.)
        self.assertEqual(stops("even", None), [57, 75])
        self.assertEqual(stops("even_more", None), [53, 67, 81])        # the plan not given: one more, as before
        self.assertEqual(stops("even_more", 3), [53, 67, 81])
        self.assertEqual(stops("even_more", 4), [53, 67, 81])           # never two more
        self.assertEqual(stops("even_more", 2), [57, 75])               # its extra stop is behind it
        self.assertEqual(stops("even_more", 1), [57, 75])
        # Tyre life, on tyres that last 25 laps and fade fast: two stops are the fewest, three the quickest.
        fig = dict(LITRES, wear_per_lap=3.0, fade_s_per_lap=0.5)
        self.assertEqual(stops("tyres", None, fig, tyre_laps=9.3), [53, 67, 81])
        self.assertEqual(stops("tyres", 3, fig, tyre_laps=9.3), [53, 67, 81])
        self.assertEqual(stops("tyres", 2, fig, tyre_laps=9.3), [54, 74])           # a plan with two keeps its two
        self.assertEqual(stops("tyres", 4, fig, tyre_laps=9.3), [50, 61, 72, 83])   # and one with four its four
        self.assertEqual(stops("tyres", 1, fig, tyre_laps=9.3), [54, 74])           # one is not enough: the fewest
        self.assertEqual(stops("tyres", 6, fig, tyre_laps=9.3), [53, 67, 81])       # six are too many: the quickest
        # The other shapes have the fewest whatever the plan had.
        for shape in ("long_first", "short_first", "even", "no_stop"):
            for planned in (None, 0, 1, 2, 3, 5):
                self.assertEqual(len(stops(shape, planned)), 2, (shape, planned))

    def test_with_a_stop_to_make_the_stops_still_fit_a_race_two_laps_longer(self):
        # Timed or not (every race is taken as run to the clock): 28 laps from lap 66 to the finish,
        # 30 if the race runs two laps long. (A race in laps used to be spread with 30 from lap 64,
        # and a timed one with 29 from lap 65.)
        plain = raceplan.respread("short_first", fig=LITRES, **self.NOW)
        timed = raceplan.respread("short_first", fig=LITRES, **self.NOW, timed=True)
        self.assertEqual((plain, timed["stop_laps"]), (timed, [41, 66]))

        def taken(stop_laps, more):
            return fixed_plan(stop_laps=stop_laps, new_tyres=plain["new_tyres"], fuel_per_lap=3.24, capacity_l=100.0,
                              **dict(self.NOW, laps_to_finish=self.NOW["laps_to_finish"] + more))

        for more in range(raceplan.EXTRA_LAPS + 1):
            self.assertIsNotNone(taken(plain["stop_laps"], more), more)
        self.assertIsNone(taken(plain["stop_laps"], 3))
        self.assertIsNone(taken([41, 64], 1))                             # what a race in laps was spread as
        # With no stop to make nothing is added: the length read in the race has settled by then.
        # 51 L is 15.74 laps: the 14.7 to the finish with the margin and the slack, not 15.7.
        late = dict(self.LATE, fuel_l=51.0)
        self.assertEqual(raceplan.respread("even", fig=LITRES, **late, timed=True)["stop_laps"], [])
        self.assertEqual(raceplan.respread("even", fig=LITRES, **late)["stop_laps"], [])
        self.assertEqual(raceplan.respread("even", fig=LITRES, **dict(late, laps_to_finish=15.7), timed=True)["stop_laps"],
                         [87])

    def test_the_stops_are_the_fewest_the_live_numbers_need_with_the_slack_and_the_race_takes_them(self):
        rng = random.Random(20261223)
        seen = {"none": 0, 0: 0, 1: 0, "more": 0, "this lap": 0, "no reserve": 0}
        for case in range(600):
            kind, fig = random_car(rng, wear=case % 4 == 0)
            fpl, epl, full = fig["fuel_per_lap"], fig.get("energy_per_lap"), full_load(fig)
            margin, timed = rng.choice([0.5, 0.5, 0.0, 1.0]), case % 2 == 0
            lap, frac = rng.randint(1, 60), round(rng.uniform(0.0, 0.95), 2)
            crossings = rng.randint(1, int(full * rng.choice([1, 2, 5])) + 2)    # times past the line, the finish the last
            carried = rng.uniform(0.02, 1.0) * full                              # laps in the car now
            now = dict(current_lap=lap, lap_frac=frac, laps_to_finish=crossings - frac,
                       fuel_l=min(fig["capacity_l"], carried * fpl * rng.choice([1.0, 1.0, 1.08])))
            if epl is not None:
                now["energy_pct"] = min(100.0, carried * epl)
            reach = now["fuel_l"] / fpl if epl is None else min(now["fuel_l"] / fpl, now["energy_pct"] / epl)
            # The fewest stops, from the rule: a stop is reached with the reserve and the slack in
            # hand, the finish with the margin and the slack (and EXTRA_LAPS more with a stop to make,
            # timed or not), and the pits at the end of this lap without the slack when they must be, and
            # without the reserve when the car reaches them on less (it must stop there).
            first = math.floor(reach + frac - RESERVE_LAPS - SLACK + 1e-9)
            must = first < 1 <= math.floor(reach + frac + 1e-9)
            seen["no reserve"] += must and math.floor(reach + frac - RESERVE_LAPS + 1e-9) < 1
            first = 1 if must else first
            most = math.floor(full - RESERVE_LAPS - SLACK + 1e-9)
            last = math.floor(full - margin - SLACK + 1e-9) - raceplan.EXTRA_LAPS
            if math.floor(reach + frac - margin - SLACK + 1e-9) >= crossings:
                fewest = 0
            elif first < 1 or last < 1:
                fewest = None
            else:
                fewest = next((n for n in range(1, min(crossings, 61)) if (n == 1 or most >= 1)
                               and first + (n - 1) * most + last >= crossings), None)
            seen["none" if fewest is None else fewest if fewest < 2 else "more"] += 1
            more = dict(margin_laps=margin, timed=timed, tyre_laps=rng.uniform(0.0, 20.0))
            race = dict(now, fuel_per_lap=fpl, capacity_l=fig["capacity_l"], energy_per_lap=epl,
                        fuel_ratio_lap=fig.get("fuel_ratio_lap"), margin_laps=margin)
            for shape in raceplan.NAMES:
                got = raceplan.respread(shape, fig=fig, **now, **more)
                with self.subTest(case=case, kind=kind, fig=fig, now=now, margin=margin, timed=timed, shape=shape, got=got,
                                  fewest=fewest):
                    if fewest is None:
                        self.assertIsNone(got)
                        continue
                    laps = got["stop_laps"]
                    if shape == "even_more":
                        self.assertIn(len(laps), (fewest, fewest + 1))
                    elif shape == "tyres":
                        self.assertGreaterEqual(len(laps), fewest)       # (its stops are by the life of a set)
                    else:
                        self.assertEqual(len(laps), fewest)              # never a stop more than it needs
                    # The race's own sums take them (a stop this lap as one to be made, as the
                    # engineer works it), and with a stop to make up to EXTRA_LAPS more too.
                    for extra in (range(raceplan.EXTRA_LAPS + 1) if laps else (0,)):
                        plan = fixed_plan(stop_laps=laps, new_tyres=got["new_tyres"], made_now=True,
                                          **dict(race, laps_to_finish=now["laps_to_finish"] + extra))
                        self.assertIsNotNone(plan, extra)
                        self.assertEqual([s["lap"] for s in plan["stops"]], laps)
                    # No stint at the edge of its load.
                    stints = [b - a for a, b in zip([lap - 1] + laps, laps + [lap + crossings - 1])]
                    if not laps:
                        self.assertLessEqual(crossings - frac, reach - margin - SLACK + 1e-9)
                        continue
                    if laps[0] == lap and must:
                        seen["this lap"] += shape == "long_first"
                    else:
                        self.assertLessEqual(stints[0] - frac, reach - RESERVE_LAPS - SLACK + 1e-9)
                    for n in stints[1:-1]:
                        self.assertLessEqual(n, full - RESERVE_LAPS - SLACK + 1e-9)
                    self.assertLessEqual(stints[-1] + raceplan.EXTRA_LAPS, full - margin - SLACK + 1e-9)
        for key, least in (("none", 5), (0, 40), (1, 100), ("more", 100), ("this lap", 5), ("no reserve", 3)):
            self.assertGreaterEqual(seen[key], least, seen)       # every kind of race was looked at


class NothingToPlanOnTests(unittest.TestCase):
    def test_no_figures_or_no_race_is_an_empty_list_and_never_an_error(self):
        for kw in (dict(race_laps=94, fig={}), dict(race_laps=94, fig=None), dict(race_laps=94, fig="x"),
                   dict(race_laps=94, fig={"fuel_per_lap": 3.27}), dict(race_laps=94, fig={"capacity_l": 100.0}),
                   dict(race_laps=None, fig=LITRES), dict(race_laps=0, fig=LITRES), dict(race_laps="94", fig=LITRES),
                   dict(race_laps=float("nan"), fig=LITRES), dict(race_laps=10 ** 7, fig=LITRES),
                   dict(race_laps=94, fig=LITRES, tyre_sets="four"), dict(race_laps=94, fig=LITRES, tyre_sets=[4])):
            with self.subTest(kw=kw):
                self.assertEqual(raceplan.spreads(**kw), [])

    def test_odd_extras_are_taken_as_none_given(self):
        plain = raceplan.spreads(race_laps=94, fig=LITRES)
        for kw in (dict(formation_laps=None), dict(formation_laps="one"), dict(formation_laps=-3),
                   dict(start_energy_pct=60), dict(start_energy_pct="full"), dict(margin_laps=None)):
            with self.subTest(kw=kw):       # (a car without virtual energy has no energy to start on)
                self.assertEqual(raceplan.spreads(race_laps=94, fig=LITRES, **kw), plain)
        self.assertEqual(raceplan.spreads(race_laps=62, fig=GT3, start_energy_pct=500),
                         raceplan.spreads(race_laps=62, fig=GT3))

    def test_a_car_that_cannot_do_a_lap_on_a_full_load_has_no_spread(self):
        self.assertEqual(raceplan.spreads(race_laps=94, fig={"fuel_per_lap": 50.0, "capacity_l": 20.0}), [])


PLAN = {"game": "lmu", "track": "Circuit de la Sarthe", "car": "GT3 Evo (992)", "cls": "GT3",
        "race": {"laps": 94, "tyre_sets": 4, "formation_laps": 1}, "shape": "short_first",
        "stop_laps": [4, 34, 64], "new_tyres": [False, True, None],
        "start": {"energy_pct": 16, "energy_laps": 4.9, "fuel_ratio": 0.92, "fuel_l": 14.7, "fuel_laps": 5.1},
        "fig": {"fuel_per_lap": 2.9, "capacity_l": 110.0, "energy_per_lap": 3.27, "fuel_ratio_lap": 0.89}}
KEPT = dict(PLAN, v=1, saved="2026-12-20 18:05", name="Short first")


class SavedPlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "logs"
        self.file = self.folder / "race-plan.json"

    def files(self):
        return sorted(p.name for p in self.folder.iterdir())

    def test_a_plan_saved_is_the_plan_loaded(self):
        self.assertIsNone(raceplan.load(self.folder))               # no folder yet: no plan, no error
        self.assertEqual(raceplan.read(self.folder), (None, "none"))
        kept = raceplan.save(self.folder, PLAN, saved="2026-12-20 18:05")
        self.assertEqual(kept, KEPT)
        self.assertEqual(self.files(), ["race-plan.json"])
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")), KEPT)
        self.assertEqual(raceplan.load(self.folder), KEPT)
        self.assertEqual(raceplan.load(str(self.folder)), KEPT)
        self.assertEqual(raceplan.read(self.folder), (KEPT, "ok"))
        # A second plan takes the place of the first.
        again = raceplan.save(self.folder, dict(PLAN, shape="even", stop_laps=[24, 47, 71]), saved="2026-12-21 09:00")
        self.assertEqual((again["shape"], again["name"], again["saved"]), ("even", "Even split", "2026-12-21 09:00"))
        self.assertEqual(raceplan.load(self.folder), again)
        self.assertEqual(self.files(), ["race-plan.json"])

    def test_a_spread_picked_on_the_page_is_kept_and_spread_again_from_what_is_kept(self):
        spread = by_key(raceplan.spreads(race_laps=94, fig=RATIO))["long_first"]
        kept = raceplan.save(self.folder, {"game": "lmu", "track": "Somewhere", "car": "A car", "cls": "GT3",
                                           "race": {"laps": 94}, "shape": spread["key"], "stop_laps": spread["stop_laps"],
                                           "new_tyres": spread["new_tyres"], "start": spread["start"], "fig": RATIO})
        self.assertEqual((kept["stop_laps"], kept["new_tyres"], kept["start"], kept["fig"]),
                         (spread["stop_laps"], spread["new_tyres"], spread["start"], RATIO))
        loaded = raceplan.load(self.folder)
        self.assertEqual(by_key(raceplan.spreads(race_laps=loaded["race"]["laps"], fig=loaded["fig"]))["long_first"], spread)

    def test_the_stamp_is_the_time_it_was_saved_when_none_is_given(self):
        for stamp in (None, "yesterday", 20261220, "2026-12-20T18:05"):
            kept = raceplan.save(self.folder, PLAN, saved=stamp)
            self.assertRegex(kept["saved"], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")
        with mock.patch.object(raceplan.time, "strftime", return_value="2026-12-20 18:06") as clock:
            self.assertEqual(raceplan.save(self.folder, PLAN)["saved"], "2026-12-20 18:06")
            raceplan.load(self.folder)
            raceplan.clean(PLAN)
            raceplan.spreads(race_laps=94, fig=RATIO)
            raceplan.respread("even", fig=LITRES, current_lap=40, lap_frac=0.3, laps_to_finish=54.7, fuel_l=60.0)
        clock.assert_called_once_with("%Y-%m-%d %H:%M")          # the one clock in the module

    def test_only_known_keys_with_numbers_bools_and_known_words_are_kept(self):
        dirty = dict(PLAN, v=1, saved="2026-12-20 18:05", note="<script>alert(1)</script>", path="C:\\somewhere\\else",
                     name="<b>Mine</b>", game="another game", drivers=["A", "B"],
                     race={"laps": 94, "minutes": 190, "tyre_sets": "four", "formation_laps": 99, "why": "because"},
                     new_tyres=[False, "yes", 1, True, True],
                     start={"energy_pct": 16, "energy_laps": "4.9", "fuel_ratio": 0.92, "fuel_l": float("inf"), "say": "hi"},
                     fig={"fuel_per_lap": 2.9, "capacity_l": 110.0, "energy_per_lap": "3.27", "lap_s": -5, "secret": 1,
                          "fade_s_per_lap": {"v": 0.04, "from": "measured"}})
        self.assertEqual(raceplan.clean(dirty), {
            "v": 1, "saved": "2026-12-20 18:05", "game": None, "track": "Circuit de la Sarthe", "car": "GT3 Evo (992)",
            "cls": "GT3", "race": {"laps": 94}, "shape": "short_first", "name": "Short first",
            "stop_laps": [4, 34, 64], "new_tyres": [False, None, None],
            "start": {"energy_pct": 16, "energy_laps": None, "fuel_ratio": 0.92, "fuel_l": None, "fuel_laps": None},
            "fig": {"fuel_per_lap": 2.9, "capacity_l": 110.0, "fade_s_per_lap": 0.04}})
        self.assertEqual(raceplan.clean(KEPT), KEPT)                # a clean plan is left as it is
        self.assertEqual(raceplan.clean(raceplan.clean(dirty)), raceplan.clean(dirty))
        self.assertEqual(raceplan.clean(dict(PLAN, race={"minutes": 190.5}))["race"], {"minutes": 190.5})
        self.assertEqual(raceplan.clean(dict(PLAN, new_tyres=None))["new_tyres"], [None, None, None])
        self.assertEqual(raceplan.clean(dict(PLAN, shape="no_stop", stop_laps=[]))["stop_laps"], [])

    def test_a_track_or_car_name_is_short_and_holds_only_letters_digits_and_a_few_marks(self):
        self.assertEqual(raceplan.short_name("N\u00fcrburgring - GP (24h)"), "N\u00fcrburgring - GP (24h)")
        self.assertEqual(raceplan.short_name("Spa & Co. 'Short' _v2"), "Spa & Co. 'Short' _v2")
        self.assertEqual(raceplan.short_name("<img src=x onerror=1>"), "img srcx onerror1")
        self.assertEqual(raceplan.short_name("..\\..\\logs/../x.json"), "....logs..x.json")
        self.assertEqual(raceplan.short_name("  a\tb\r\n  c\x00d  "), "a b cd")
        self.assertEqual(raceplan.short_name("{\"a\": [1, 2]}; $(rm) `x` %s #1 @home"), "a 1 2 (rm) x s 1 home")
        self.assertEqual(len(raceplan.short_name("x" * 500)), 80)
        for nothing in ("", "   ", "<>/\\", None, 7, ["Spa"], {"a": 1}):
            self.assertIsNone(raceplan.short_name(nothing))
        kept = raceplan.clean(dict(PLAN, track="Spa <b>bold</b>", car=["x"], cls="GT3 / Pro"))
        self.assertEqual((kept["track"], kept["car"], kept["cls"]), ("Spa bboldb", None, "GT3 Pro"))

    def test_what_is_not_a_plan_is_none(self):
        for bad in (None, "plan", 7, [], {}, dict(PLAN, shape="sideways"), dict(PLAN, shape=None), dict(PLAN, stop_laps=None),
                    dict(PLAN, shape=[]), dict(PLAN, shape={}), dict(PLAN, shape=["even"]), dict(PLAN, shape={"even": 1}),
                    dict(PLAN, shape=("even",)), dict(PLAN, shape=7), dict(PLAN, race={"laps": 10 ** 400}),
                    dict(PLAN, race={"minutes": 10 ** 400}), dict(PLAN, stop_laps=[4, 34, 10 ** 400]),
                    dict(PLAN, stop_laps="4,34,64"), dict(PLAN, stop_laps=[34, 4, 64]), dict(PLAN, stop_laps=[4, 4, 64]),
                    dict(PLAN, stop_laps=[4.0, 34, 64]), dict(PLAN, stop_laps=[True, 34, 64]), dict(PLAN, stop_laps=[0, 34]),
                    dict(PLAN, stop_laps=[4, 34, 10 ** 6]), dict(PLAN, stop_laps=list(range(1, 200))),
                    dict(PLAN, race=None), dict(PLAN, race={}), dict(PLAN, race={"laps": "94"}), dict(PLAN, race={"laps": 0}),
                    dict(PLAN, race={"minutes": float("nan")})):
            with self.subTest(bad=bad):
                self.assertIsNone(raceplan.clean(bad))
                self.assertIsNone(raceplan.save(self.folder, bad))
        self.assertFalse(self.folder.exists())                      # nothing was written for any of them

    def test_the_file_is_written_to_a_name_of_its_own_and_moved_into_place(self):
        raceplan.save(self.folder, PLAN, saved="2026-12-20 18:05")
        real, moves = os.replace, []

        def spy(src, dst):
            # The whole new plan is in the temporary file before it takes the old one's place.
            moves.append((Path(src).name, Path(dst).name, json.loads(Path(src).read_text(encoding="utf-8"))["shape"],
                          json.loads(Path(dst).read_text(encoding="utf-8"))["shape"]))
            return real(src, dst)

        with mock.patch.object(raceplan.os, "replace", spy):
            raceplan.save(self.folder, dict(PLAN, shape="even"), saved="2026-12-20 18:06")
        self.assertEqual(moves, [(f"race-plan.json.{os.getpid()}-{threading.get_ident()}.tmp", "race-plan.json",
                                  "even", "short_first")])
        self.assertEqual(self.files(), ["race-plan.json"])
        self.assertEqual(raceplan.load(self.folder)["shape"], "even")

    def test_a_write_that_fails_leaves_the_plan_there_was(self):
        raceplan.save(self.folder, PLAN, saved="2026-12-20 18:05")
        with mock.patch.object(raceplan.os, "replace", side_effect=OSError("disk")):
            self.assertIsNone(raceplan.save(self.folder, dict(PLAN, shape="even")))
        self.assertEqual(self.files(), ["race-plan.json"])          # and no temporary file is left behind
        self.assertEqual(raceplan.load(self.folder), KEPT)
        # A folder that cannot be made (a file is in the way): no plan, no error.
        self.assertIsNone(raceplan.save(self.file / "under-a-file", PLAN))
        self.assertIsNone(raceplan.load(self.file / "under-a-file"))
        self.assertIsNone(raceplan.save(None, PLAN))
        self.assertIsNone(raceplan.load(None))
        self.assertFalse(raceplan.clear(None))

    def test_a_damaged_file_is_no_plan_never_an_error_and_never_deleted(self):
        self.folder.mkdir()
        for junk in (b"", b"{\"v\": 1, \"shape\": \"even\", \"stop_laps\": [24, 47", b"[1, 2, 3]", b"\"plan\"", b"null",
                     b"\xff\xfe\x00not text", b"{\"v\": \"1\"}", b"{\"v\": true, \"shape\": \"even\"}",
                     b"{\"shape\": \"even\", \"stop_laps\": [], \"race\": {\"laps\": 9}}",
                     json.dumps(dict(KEPT, shape="sideways")).encode(), b"[" * 100000,
                     # A shape that is a list or an object, and a race of a number 400 digits long.
                     json.dumps(dict(KEPT, shape=[])).encode(), json.dumps(dict(KEPT, shape={})).encode(),
                     json.dumps(dict(KEPT, shape={"even": ["x"]})).encode(), json.dumps(dict(KEPT, shape=["even"])).encode(),
                     json.dumps(dict(KEPT, race={"laps": 10 ** 400})).encode(),
                     json.dumps(dict(KEPT, race={"minutes": -10 ** 400}, v=1)).encode()):
            with self.subTest(junk=junk[:30]):
                self.file.write_bytes(junk)
                self.assertIsNone(raceplan.load(self.folder))
                self.assertEqual(raceplan.read(self.folder), (None, "damaged"))
                self.assertFalse(raceplan.clear(self.folder))       # not ours to delete
                self.assertEqual(self.file.read_bytes(), junk)
        # Saving a new plan puts the damaged file aside and keeps it.
        self.file.write_bytes(b"{half a plan")
        self.assertEqual(raceplan.save(self.folder, PLAN, saved="2026-12-20 18:05"), KEPT)
        self.assertEqual(self.files(), ["race-plan.bad.json", "race-plan.json"])
        self.assertEqual((self.folder / "race-plan.bad.json").read_bytes(), b"{half a plan")
        self.assertEqual(raceplan.load(self.folder), KEPT)
        # So it does for a shape that is a list or an object and for a number 400 digits long: the
        # file does not stay in the way until it is deleted by hand.
        for junk in (json.dumps(dict(KEPT, shape=[])).encode(), json.dumps(dict(KEPT, shape={"a": 1})).encode(),
                     json.dumps(dict(KEPT, race={"laps": 10 ** 400})).encode()):
            with self.subTest(junk=junk[-40:]):
                self.file.write_bytes(junk)
                self.assertEqual(raceplan.save(self.folder, PLAN, saved="2026-12-20 18:05"), KEPT)
                self.assertEqual(self.files(), ["race-plan.bad.json", "race-plan.json"])
                self.assertEqual((self.folder / "race-plan.bad.json").read_bytes(), junk)
                self.assertEqual(raceplan.read(self.folder), (KEPT, "ok"))
                self.assertTrue(raceplan.clear(self.folder))

    def test_a_number_hundreds_of_digits_long_is_not_a_number_and_never_an_error(self):
        huge = 10 ** 400                                     # (json reads it as a whole number too large for a float)
        kept = raceplan.clean(dict(PLAN, race={"laps": 94, "tyre_sets": huge, "formation_laps": -huge},
                                   start=dict(PLAN["start"], energy_pct=huge, fuel_l=-huge),
                                   fig=dict(PLAN["fig"], fuel_per_lap=huge, lap_s={"v": huge})))
        self.assertEqual(kept["race"], {"laps": 94})
        self.assertEqual(kept["start"], dict(PLAN["start"], energy_pct=None, fuel_l=None))
        self.assertEqual(kept["fig"], {"capacity_l": 110.0, "energy_per_lap": 3.27, "fuel_ratio_lap": 0.89})
        # In the file: where the plan can do without the number it is the plan it still is.
        self.folder.mkdir()
        self.file.write_text(json.dumps(dict(KEPT, start=dict(KEPT["start"], fuel_l=huge), fig={"lap_s": huge})),
                             encoding="utf-8")
        want = dict(KEPT, start=dict(KEPT["start"], fuel_l=None), fig={})
        self.assertEqual(raceplan.read(self.folder), (want, "ok"))
        self.assertEqual(raceplan.load(self.folder), want)
        self.assertEqual(raceplan.save(self.folder, PLAN, saved="2026-12-20 18:05"), KEPT)       # and is replaced as usual
        self.assertEqual(self.files(), ["race-plan.json"])
        self.assertTrue(raceplan.clear(self.folder))

    def test_a_move_refused_because_another_thread_holds_the_file_is_tried_again(self):
        # Windows refuses a move onto a file at the instant another thread has it open to read.
        raceplan.save(self.folder, PLAN, saved="2026-12-20 18:05")
        real, waits = os.replace, []
        for refused, saved in ((1, True), (3, True), (4, False), (9, False)):
            calls = []

            def busy(src, dst):
                calls.append(Path(dst).name)
                if len(calls) <= refused:
                    raise PermissionError(13, "The process cannot access the file")
                return real(src, dst)

            was = raceplan.load(self.folder)
            del waits[:]
            with self.subTest(refused=refused), mock.patch.object(raceplan.os, "replace", busy), \
                    mock.patch.object(raceplan, "_pause", waits.append):
                got = raceplan.save(self.folder, dict(PLAN, stop_laps=[refused, 34, 64]), saved="2026-12-21 09:00")
                if saved:
                    self.assertEqual(got["stop_laps"], [refused, 34, 64])
                    self.assertEqual(raceplan.load(self.folder), got)
                    self.assertEqual(waits, [0.02] * refused)           # 20 ms before each new try
                else:
                    self.assertIsNone(got)                              # three more tries, then it gives up
                    self.assertEqual((calls, waits), (["race-plan.json"] * 4, [0.02] * 3))
                    self.assertEqual(raceplan.load(self.folder), was)   # the plan there was is still there
                self.assertEqual(self.files(), ["race-plan.json"])      # and no temporary file is left behind
        # Putting a damaged file aside is tried again the same way.
        self.file.write_bytes(b"{half a plan")
        calls, refused = [], 2
        with mock.patch.object(raceplan.os, "replace", busy), mock.patch.object(raceplan, "_pause", waits.append):
            self.assertEqual(raceplan.save(self.folder, PLAN, saved="2026-12-20 18:05"), KEPT)
        self.assertEqual(calls, ["race-plan.bad.json"] * 3 + ["race-plan.json"])
        self.assertEqual((self.folder / "race-plan.bad.json").read_bytes(), b"{half a plan")
        # Any other refusal by the disk is not tried again.
        with mock.patch.object(raceplan.os, "replace", side_effect=OSError("disk")) as move, \
                mock.patch.object(raceplan, "_pause") as wait:
            self.assertIsNone(raceplan.save(self.folder, dict(PLAN, shape="even")))
        self.assertEqual((move.call_count, wait.call_count), (1, 0))

    def test_a_read_refused_because_another_thread_holds_the_file_is_tried_again(self):
        # And a read at the instant another thread moves a new plan into place.
        raceplan.save(self.folder, PLAN, saved="2026-12-20 18:05")
        raw = self.file.read_bytes()
        busy = PermissionError(13, "The process cannot access the file")
        for refused in (1, 3):
            with self.subTest(refused=refused), mock.patch.object(raceplan, "_pause") as wait, \
                    mock.patch.object(raceplan.Path, "read_bytes", side_effect=[busy] * refused + [raw]) as look:
                self.assertEqual(raceplan.load(self.folder), KEPT)
                self.assertEqual(look.call_count, refused + 1)
                self.assertEqual(wait.call_args_list, [mock.call(0.02)] * refused)
        # Refused four times running: unreadable, as before, and nothing is changed or raised.
        with mock.patch.object(raceplan, "_pause") as wait, \
                mock.patch.object(raceplan.Path, "read_bytes", side_effect=busy) as look:
            self.assertEqual(raceplan.read(self.folder), (None, "unreadable"))
            self.assertEqual((look.call_count, wait.call_count), (4, 3))
            self.assertIsNone(raceplan.load(self.folder))
            self.assertIsNone(raceplan.save(self.folder, dict(PLAN, shape="even")))
            self.assertFalse(raceplan.clear(self.folder))
        self.assertEqual(self.file.read_bytes(), raw)
        # A file that is not there is not waited for.
        with mock.patch.object(raceplan, "_pause") as wait:
            self.assertTrue(raceplan.clear(self.folder))
            self.assertEqual(raceplan.read(self.folder), (None, "none"))
        self.assertEqual(wait.call_count, 0)

    def test_a_delete_refused_because_another_thread_holds_the_file_is_tried_again(self):
        # Windows refuses a delete at the instant another thread has the file open to read.
        real, at = Path.unlink, self.file

        for refused, gone in ((1, True), (3, True), (4, False), (9, False)):
            raceplan.save(self.folder, PLAN, saved="2026-12-20 18:05")
            raw, calls, waits = self.file.read_bytes(), [], []

            def busy(path, *a, **kw):
                calls.append(path.name)
                if len(calls) <= refused:
                    raise PermissionError(13, "The process cannot access the file")
                return real(path, *a, **kw)

            with self.subTest(refused=refused), mock.patch.object(raceplan.Path, "unlink", busy), \
                    mock.patch.object(raceplan, "_pause", waits.append):
                self.assertIs(raceplan.clear(self.folder), gone)
                if gone:
                    self.assertEqual((calls, waits), (["race-plan.json"] * (refused + 1), [0.02] * refused))
                    self.assertEqual(self.files(), [])
                    self.assertIsNone(raceplan.load(self.folder))
                else:                                                   # three more tries, then it gives up
                    self.assertEqual((calls, waits), (["race-plan.json"] * 4, [0.02] * 3))
                    self.assertEqual(at.read_bytes(), raw)              # and the plan is still there
        # Any other refusal by the disk is not tried again, and a file another thread removed first is gone.
        for refusal, gone in ((OSError("disk"), False), (FileNotFoundError(2, "No such file"), True)):
            with mock.patch.object(raceplan.Path, "unlink", side_effect=refusal) as delete, \
                    mock.patch.object(raceplan, "_pause") as wait:
                self.assertIs(raceplan.clear(self.folder), gone)
            self.assertEqual((delete.call_count, wait.call_count), (1, 0))

    def test_a_newer_versions_file_is_left_alone(self):
        self.folder.mkdir()
        newer = json.dumps(dict(KEPT, v=2, legs=[{"to": 30}], shape="spiral")).encode()
        self.file.write_bytes(newer)
        self.assertIsNone(raceplan.load(self.folder))
        self.assertEqual(raceplan.read(self.folder), (None, "newer"))
        self.assertIsNone(raceplan.save(self.folder, PLAN))         # never written over
        self.assertFalse(raceplan.clear(self.folder))               # never deleted
        self.assertEqual(self.file.read_bytes(), newer)
        self.assertEqual(self.files(), ["race-plan.json"])
        # Even one this version could read, were it not for the number.
        self.file.write_bytes(json.dumps(dict(KEPT, v=7)).encode())
        self.assertIsNone(raceplan.load(self.folder))

    def test_clearing_forgets_the_plan(self):
        self.assertTrue(raceplan.clear(self.folder))                # nothing there: nothing to forget
        raceplan.save(self.folder, PLAN)
        self.assertTrue(raceplan.clear(self.folder))
        self.assertEqual(self.files(), [])
        self.assertIsNone(raceplan.load(self.folder))
        self.assertTrue(raceplan.clear(self.folder))

    def test_the_file_holds_no_text_but_the_names_and_the_fixed_words(self):
        raceplan.save(self.folder, dict(PLAN, note="free text", idea="anything"), saved="2026-12-20 18:05")
        data = json.loads(self.file.read_text(encoding="utf-8"))

        def strings(x):
            if isinstance(x, str):
                yield x
            elif isinstance(x, dict):
                for v in x.values():
                    yield from strings(v)
            elif isinstance(x, list):
                for v in x:
                    yield from strings(v)

        self.assertEqual(sorted(strings(data)), sorted(["2026-12-20 18:05", "lmu", "Circuit de la Sarthe", "GT3 Evo (992)",
                                                        "GT3", "short_first", "Short first"]))
        self.assertEqual(set(data), {"v", "saved", "game", "track", "car", "cls", "race", "shape", "name", "stop_laps",
                                     "new_tyres", "start", "fig"})


class ModuleTests(unittest.TestCase):
    def test_the_module_is_in_the_list_the_self_test_imports(self):
        tree = ast.parse((ROOT / "run.py").read_text(encoding="utf-8"))
        names = [ast.literal_eval(node.value) for node in ast.walk(tree) if isinstance(node, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == "MODULES" for t in node.targets)]
        self.assertEqual(len(names), 1)
        self.assertIn("raceplan", names[0])

    def test_it_is_pure_sums_with_nothing_of_the_engineer_or_the_network_in_it(self):
        tree = ast.parse((ROOT / "race_engineer" / "raceplan.py").read_text(encoding="utf-8"))
        ours, others = set(), set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                (ours if node.level else others).update([node.module] if node.module else [a.name for a in node.names])
            elif isinstance(node, ast.Import):
                others.update(a.name for a in node.names)
        self.assertEqual(ours, {"plans", "undercut"})
        self.assertEqual(others, {"__future__", "dataclasses", "json", "math", "os", "pathlib", "re", "threading", "time"})


class ExtraLapsDocsTests(unittest.TestCase):
    """The worked examples in docs/STRATEGY.md and the spreads answer in docs/API.md say what the
    sums give now that every plan has room for EXTRA_LAPS laps more (they said short first 4, 30, 30,
    30, a GT3 in 61 laps, and room for one lap in a race given in minutes only)."""

    @staticmethod
    def text(name: str) -> str:
        return " ".join((ROOT / "docs" / name).read_text(encoding="utf-8").split())

    def says(self, text: str, words: str, name: str = "STRATEGY.md") -> None:
        # (Not assertIn: a failure would print the whole document.)
        self.assertTrue(words in text, f"{name} does not say: {words}")

    def test_the_owners_example_is_what_the_spreads_give(self):
        found = by_key(raceplan.spreads(race_laps=94, fig=LITRES))
        words = {key: ", ".join(map(str, stint_laps(found[key])[:-1])) + " and " + str(stint_laps(found[key])[-1])
                 for key in found}
        stops = {key: ", ".join(map(str, found[key]["stop_laps"][:-1])) + " and " + str(found[key]["stop_laps"][-1])
                 for key in found}
        doc = self.text("STRATEGY.md")
        self.says(doc, f"{words['long_first']} (long first, stops at the end of laps {stops['long_first']})")
        self.says(doc, f"{words['short_first']} (short first: {stops['short_first']};")
        self.says(doc, f"{words['even']} (even: {stops['even']})")
        self.says(doc, f"so it starts on {found['short_first']['start']['fuel_l']} L")

    def test_the_gt3_garage_example_is_what_the_spreads_give(self):
        short = by_key(raceplan.spreads(race_laps=59, fig=GT3))["short_first"]
        first, last = stint_laps(short)
        doc = self.text("STRATEGY.md")
        self.says(doc, f"in a 59-lap race, short first (stints of {first} and {last} laps")
        self.says(doc, f"**Virtual Energy {short['start']['energy_pct']}% ({short['start']['energy_laps']} laps)**, "
                       f"**Fuel Ratio {short['start']['fuel_ratio']}**, **{short['start']['fuel_l']} L Fuel Carried**")

    def test_no_doc_or_comment_still_gives_a_timed_race_one_lap_and_a_lap_race_none(self):
        api = self.text("API.md")
        self.says(api, "| `extra_laps` | `raceplan.EXTRA_LAPS` (2): every spread, whether the race was given in laps "
                       "or minutes, also fits the race up to this many laps longer", "API.md")
        self.assertEqual(raceplan.EXTRA_LAPS, 2)       # (the docs give the number: change them with it)
        server = " ".join((ROOT / "race_engineer" / "server.py").read_text(encoding="utf-8").split())
        for name, text in (("API.md", api), ("STRATEGY.md", self.text("STRATEGY.md")), ("server.py", server)):
            for stale in ("fits a race one lap longer", "fits the race one lap longer", "one lap longer too",
                          "also fit a race one lap longer",
                          "taking the extra lap.", "it can turn out a lap longer than planned"):
                self.assertFalse(stale in text, f"{name} still says: {stale}")


if __name__ == "__main__":
    unittest.main()
