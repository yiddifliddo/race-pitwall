"""Team races: driver swaps on the pit stops (team.py, and its use in plans.py, the Engineer,
the voice, the pages, the readers and the simulator).

The team comes from Le Mans Ultimate's pit menu (its DRIVER item), else from --drivers. The
race's driver rules (--max-stint-min, --min-drive-min, --share) come from the command line,
because neither game gives them. With one driver nothing changes.
"""
from __future__ import annotations

import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import test_lmu_source as lmu_tests                      # (the module, so its tests are not run twice)
from race_engineer import lmu_source as lmu
from race_engineer import team as teammod
from race_engineer.engineer import Engineer
from race_engineer.pitcalls import PitCalls
from race_engineer.plans import Assumptions, build_plans
from race_engineer.simulator import Simulator
from race_engineer.team import Crew, Rules, Tracker

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "race_engineer" / "web"
DATA = Path(__file__).resolve().parent / "data"
TEAM = ("Test Driver", "Test Driver 2", "Test Driver 3")
HOUR = 3600.0

# The simulator's Hypercar from the start of a race: 90 L, 3.6 L and 7.4% energy a lap, 104 s laps.
HYPER = dict(current_lap=1, lap_frac=0.0, fuel_l=90.0, fuel_per_lap=3.6, capacity_l=90.0, energy_pct=100.0,
             energy_per_lap=7.4, tyre_tread=100.0, tyre_rate=1.9, tyre_sets_left=None)


def crew(**kw) -> Crew:
    base = dict(names=TEAM, current=0, driven_s=(0.0, 0.0, 0.0), block_s=0.0, lap_s=104.0)
    return Crew(**{**base, **kw})


def stint_times(plan: dict, lap_s: float = 104.0) -> list[float]:
    """Each stint's time as team.py counts it: its laps, plus the stop before it."""
    stops = plan["stops"]
    out = [stops[0]["in_laps"] * lap_s]
    out += [s["in_laps"] * lap_s + p["est_stop_s"] for p, s in zip(stops, stops[1:])]
    return out


# -- choosing the swaps ------------------------------------------------------------
class AssignTests(unittest.TestCase):
    """team.assign on made-up stints: two drivers, four one-hour stints unless said."""

    def two(self, **kw) -> Crew:
        return Crew(**{**dict(names=("A", "B"), current=0, driven_s=(0.0, 0.0), block_s=0.0, lap_s=100.0), **kw})

    def test_one_swap_halfway_shares_the_driving_equally(self):
        self.assertEqual(teammod.assign(self.two(max_stint_s=2 * HOUR), [HOUR] * 4, [0.0] * 3, [0.0] * 3,
                                        [10, 20, 30]), [0, 0, 1, 1])

    def test_a_swap_goes_where_it_is_hidden(self):
        # Halfway the swap would add 15 s to the stop; swapping at the first and third stops
        # shares the driving just as well and costs nothing in the pits.
        self.assertEqual(teammod.assign(self.two(max_stint_s=2 * HOUR), [HOUR] * 4, [0.0, 15.0, 0.0], [0.0] * 3,
                                        [10, 20, 30]), [0, 1, 1, 0])

    def test_a_swap_goes_to_a_full_fill(self):
        # One swap, either side of a 1-minute stint, shares the driving just as well: it goes to the
        # stop that is a full fill, not the splash (W_PARTIAL).
        stints, lost, laps = [HOUR, 60.0, HOUR], [0.0, 0.0], [10, 11]
        self.assertEqual(teammod.assign(self.two(), stints, lost, [teammod.W_PARTIAL, 0.0], laps), [0, 0, 1])
        self.assertEqual(teammod.assign(self.two(), stints, lost, [0.0, teammod.W_PARTIAL], laps), [0, 1, 1])

    def test_a_preference_never_adds_a_swap(self):
        # Swapping at the first and third stops instead of a splash at the second costs a swap more.
        self.assertEqual(teammod.assign(self.two(max_stint_s=2 * HOUR), [HOUR] * 4, [0.0] * 3,
                                        [0.0, teammod.W_PARTIAL, 0.0], [10, 20, 30]), [0, 0, 1, 1])

    def test_never_over_the_maximum_stint(self):
        self.assertEqual(teammod.assign(self.two(max_stint_s=HOUR), [HOUR] * 4, [0.0] * 3, [0.0] * 3,
                                        [10, 20, 30]), [0, 1, 0, 1])

    def test_the_time_already_in_the_car_counts(self):
        # Driver A has done 1.5 hours of a 2-hour maximum: A must hand over at the first stop.
        seq = teammod.assign(self.two(max_stint_s=2 * HOUR, block_s=1.5 * HOUR, driven_s=(1.5 * HOUR, 0.0)),
                             [0.5 * HOUR, HOUR, HOUR, HOUR], [0.0] * 3, [0.0] * 3, [10, 20, 30])
        self.assertEqual(seq[:2], [0, 1])

    def test_the_minimum_beats_the_share(self):
        # C is to drive nothing by the share, but must drive an hour by the minimum.
        three = Crew(names=("A", "B", "C"), current=0, driven_s=(0.0,) * 3, block_s=0.0, lap_s=100.0,
                     min_drive_s=HOUR, weights=(1.0, 1.0, 0.0))
        seq = teammod.assign(three, [HOUR] * 4, [0.0] * 3, [0.0] * 3, [10, 20, 30])
        self.assertEqual(seq.count(2), 1)
        self.assertEqual(sorted(seq.count(i) for i in range(3)), [1, 1, 2])

    def test_a_shown_swap_is_held(self):
        # Swapping at the first of two stints is fairer, but "no swap" was already shown for it.
        free = teammod.assign(self.two(), [HOUR, HOUR], [0.0], [0.0], [10])
        held = teammod.assign(self.two(hold=(10, None)), [HOUR, HOUR], [0.0], [0.0], [10])
        self.assertEqual((free, held), ([0, 1], [0, 0]))
        other_lap = teammod.assign(self.two(hold=(11, None)), [HOUR, HOUR], [0.0], [0.0], [10])
        self.assertEqual(other_lap, [0, 1])

    def test_a_24_hour_race_is_quick_enough(self):
        four = Crew(names=("A", "B", "C", "D"), current=0, driven_s=(0.0,) * 4, block_s=0.0, lap_s=104.0,
                    max_stint_s=2 * HOUR, min_drive_s=3 * HOUR)
        teammod._cache.clear()
        t = time.perf_counter()
        seq = teammod.assign(four, [1440.0] * 61, [0.0] * 60, [0.0] * 60, list(range(60)))
        self.assertLess(time.perf_counter() - t, 0.2)
        self.assertEqual(sorted(seq.count(i) for i in range(4)), [15, 15, 15, 16])
        run = 1
        for a, b in zip(seq, seq[1:]):                 # never more than 5 stints of 24 min in a row
            run = run + 1 if a == b else 1
            self.assertLessEqual(run, 5)


# -- the plans -----------------------------------------------------------------------
class PlanTests(unittest.TestCase):
    def test_solo_plans_are_unchanged(self):
        race = dict(HYPER, laps_to_finish=6 * HOUR / 104.0)
        plain = build_plans(**race)
        self.assertEqual(build_plans(**race, crew=None), plain)
        one = Crew(names=("Test Driver",), current=0, driven_s=(0.0,), block_s=0.0, lap_s=104.0, max_stint_s=600.0)
        self.assertEqual(build_plans(**race, crew=one), plain)             # one driver: nothing changes
        for p in plain:
            self.assertIsNone(p["drivers"])
            self.assertTrue(all(s["swap_to"] is None and s["swap_extra_s"] is None for s in p["stops"]))

    def test_six_hours_three_drivers_two_hour_stints(self):
        race = dict(HYPER, laps_to_finish=6 * HOUR / 104.0)
        plain = {p["key"]: p for p in build_plans(**race)}
        for p in build_plans(**race, crew=crew(max_stint_s=2 * HOUR, min_drive_s=1.5 * HOUR)):
            # Fuel stints of about 23 minutes: the 2-hour rule needs no extra stop.
            self.assertEqual([s["lap"] for s in p["stops"]], [s["lap"] for s in plain[p["key"]]["stops"]])
            swaps = [s for s in p["stops"] if s["swap_to"]]
            self.assertGreaterEqual(len(swaps), 3)                        # three drivers, 2 hours at most each
            for s in swaps:                                               # hidden under the energy fill
                self.assertEqual(s["swap_extra_s"], 0.0)
                self.assertGreaterEqual(s["energy_to_pct"], 56)
            self.assertEqual(p["est_time_cost_s"], plain[p["key"]]["est_time_cost_s"])
            planned = [r["planned_s"] for r in p["drivers"]]
            self.assertGreaterEqual(min(planned), 1.5 * HOUR)
            self.assertLess(max(planned) - min(planned), 0.5 * HOUR)       # about a stint at most
            self.assertIsNone(p["drivers_note"])
            # Nobody in the car more than 2 hours in a row (to the last stop).
            block = 0.0
            for j, st in enumerate(stint_times(p)):
                block = (0.0 if j and p["stops"][j - 1]["swap_to"] else block) + st
                self.assertLessEqual(block, 2 * HOUR + 1)

    def test_the_maximum_stint_brings_a_stop_forward(self):
        race = dict(HYPER, laps_to_finish=2 * HOUR / 104.0)
        p = build_plans(**race, crew=crew(max_stint_s=20 * 60.0))[0]
        for st in stint_times(p):
            self.assertLessEqual(st, 20 * 60.0 + 1)
        self.assertLessEqual(p["stops"][0]["lap"], 11)                    # 20 minutes is 11.5 laps
        # The driver in the car has done 17 minutes already: the first stop comes within 3 minutes.
        p = build_plans(**race, crew=crew(max_stint_s=20 * 60.0, block_s=17 * 60.0))[0]
        self.assertLessEqual(p["stops"][0]["in_laps"] * 104.0, 3 * 60.0)
        self.assertTrue(p["stops"][0]["swap_to"])

    def test_a_swap_not_hidden_adds_to_the_stop(self):
        race = dict(HYPER, laps_to_finish=3 * HOUR / 104.0)
        plain = {p["key"]: p for p in build_plans(**race)}
        on_top = Assumptions(swap_with_fuel=False)
        for p in build_plans(**race, crew=crew(), assume=on_top):
            base = {s["lap"]: s for s in plain[p["key"]]["stops"]}
            swaps = [s for s in p["stops"] if s["swap_to"]]
            self.assertTrue(swaps)
            for s in p["stops"]:
                extra = 20.0 if s["swap_to"] else 0.0
                self.assertEqual(s["swap_extra_s"], 20.0 if s["swap_to"] else None)
                self.assertAlmostEqual(s["est_stop_s"], base[s["lap"]]["est_stop_s"] + extra, delta=1)
            self.assertAlmostEqual(p["est_time_cost_s"], plain[p["key"]]["est_time_cost_s"] + 20.0 * len(swaps),
                                   delta=0.2)

    def test_a_swap_at_a_short_stop_adds_what_the_fuel_does_not_cover(self):
        # Two laps to go after a stop that needs only a splash, and the driver in the car is a
        # minute short of the 1-hour maximum: the swap must be made, and takes longer than the fill.
        race = dict(HYPER, energy_pct=13.0, fuel_l=12.0, laps_to_finish=3.0)
        tired = crew(driven_s=(3 * HOUR, 0.0, 0.0), block_s=HOUR - 60.0, max_stint_s=HOUR)
        p = next(p for p in build_plans(**race, crew=tired, assume=Assumptions(driver_swap_s=30.0))
                 if p["key"] == "long")
        s = p["stops"][0]
        self.assertEqual((s["lap"], s["swap_to"]), (1, "Test Driver 2"))
        fill = max(8.0 + s["add_l"] / 2.2, (s["energy_to_pct"] - (13.0 - 7.4 * s["in_laps"])) / 2.5)
        self.assertLess(fill, 30.0)
        self.assertAlmostEqual(s["swap_extra_s"], 30.0 - fill, delta=0.6)

    def test_a_minimum_that_cannot_be_met_is_said(self):
        four = Crew(names=TEAM + ("Test Driver 4",), current=0, driven_s=(0.0,) * 4, block_s=0.0, lap_s=104.0,
                    min_drive_s=2 * HOUR)
        p = build_plans(**dict(HYPER, laps_to_finish=6 * HOUR / 104.0), crew=four)[0]
        self.assertRegex(p["drivers_note"], r"^(Test Driver( \d)? is \d+ min short of the minimum\. ?)+$")

    def test_stops_are_spaced_evenly_when_a_driver_would_be_short_of_the_minimum(self):
        # A 1-hour race, two drivers, at most 20 minutes in the car, at least 27 each. Every stop
        # as late as the 20 minutes allow left a stub of a last stint: 37 and 25 minutes, short.
        # The same three stops spaced evenly give both drivers about half.
        race = dict(HYPER, laps_to_finish=HOUR / 104.0)
        two = Crew(names=TEAM[:2], current=0, driven_s=(0.0, 0.0), block_s=0.0, lap_s=104.0,
                   max_stint_s=20 * 60.0, min_drive_s=27 * 60.0)
        for p in build_plans(**race, crew=two):
            planned = [r["planned_s"] for r in p["drivers"]]
            self.assertGreaterEqual(min(planned), 27 * 60.0, p["key"])
            self.assertIsNone(p["drivers_note"], p["key"])
            for st in stint_times(p):
                self.assertLessEqual(st, 20 * 60.0 + 1)
        self.assertEqual(build_plans(**race, crew=two)[0]["stop_count"], 3)    # no stop added for it

    def test_stops_are_spaced_evenly_to_share_the_driving(self):
        # The same race with no minimum: shared equally (it was 37 and 25 minutes).
        race = dict(HYPER, laps_to_finish=HOUR / 104.0)
        two = Crew(names=TEAM[:2], current=0, driven_s=(0.0, 0.0), block_s=0.0, lap_s=104.0, max_stint_s=20 * 60.0)
        long = build_plans(**race, crew=two)[0]
        planned = [r["planned_s"] for r in long["drivers"]]
        self.assertLess(max(planned) - min(planned), 4 * 104.0)
        self.assertEqual(long["stop_count"], 3)

    def test_any_shortfall_of_the_minimum_is_said(self):
        # 29.6 minutes against a 30-minute minimum was once not said at all (30 s allowed).
        two = Crew(names=TEAM[:2], current=0, driven_s=(0.0, 0.0), block_s=0.0, lap_s=104.0, min_drive_s=1800.0)
        _, note = teammod.table(two, [1900.0, 1776.0], [0, 1])
        self.assertEqual(note, "Test Driver 2 is under a minute short of the minimum.")
        _, note = teammod.table(two, [1900.0, 1700.0], [0, 1])
        self.assertEqual(note, "Test Driver 2 is 2 min short of the minimum.")

    def test_the_share_can_be_set(self):
        p = build_plans(**dict(HYPER, laps_to_finish=6 * HOUR / 104.0), crew=crew(weights=(2.0, 1.0, 1.0)))[0]
        planned = {r["name"]: r["planned_s"] for r in p["drivers"]}
        self.assertAlmostEqual(planned["Test Driver"] / (planned["Test Driver 2"] + planned["Test Driver 3"]), 1.0,
                               delta=0.25)
        for r, share in zip(p["drivers"], (0.5, 0.25, 0.25)):
            self.assertAlmostEqual(r["target_s"], share * sum(planned.values()), delta=2)


# -- who is driving -----------------------------------------------------------------
class TrackerTests(unittest.TestCase):
    def test_time_counts_for_the_driver_in_the_car(self):
        t = Tracker(Rules(drivers=TEAM))
        for i in range(11):
            t.update(elapsed_s=100.0 + i, name="test driver", game_roster=None, in_pit=False, counting=True,
                     expected=None)
        self.assertEqual((t.current, t.current_from, t.driven["test driver"], t.block_s),
                         ("test driver", "game", 10.0, 10.0))
        t.update(elapsed_s=111.0, name="Test Driver 2", game_roster=None, in_pit=True, counting=True, expected=None)
        self.assertEqual((t.name(t.current), t.block_s, t.driven["test driver"]), ("Test Driver 2", 0.0, 11.0))
        t.update(elapsed_s=112.0, name="Test Driver 2", game_roster=None, in_pit=True, counting=True, expected=None)
        t.update(elapsed_s=140.0, name="Test Driver 2", game_roster=None, in_pit=True, counting=True, expected=None)
        self.assertEqual(t.driven["test driver 2"], 1.0)                  # a 28 s gap in the data is not driving
        t.update(elapsed_s=141.0, name="Test Driver 2", game_roster=None, in_pit=True, counting=False, expected=None)
        self.assertEqual((t.driven["test driver 2"], t.block_s), (1.0, 1.0))   # not racing: not counted

    def test_the_game_names_the_team_else_the_options(self):
        t = Tracker(Rules(drivers=("A", "B")))
        t.update(elapsed_s=0.0, name="Test Driver", game_roster=["Test Driver"], in_pit=False, counting=True,
                 expected=None)
        self.assertEqual((t.roster, t.roster_from), (("A", "B"), "options"))     # one name from the game: solo
        self.assertEqual((t.name(t.current), t.current_from), ("A", "assumed"))   # not one of the team
        t.update(elapsed_s=1.0, name="Test Driver", game_roster=list(TEAM), in_pit=False, counting=True, expected=None)
        self.assertEqual((t.roster, t.roster_from, t.name(t.current)), (TEAM, "game", "Test Driver"))
        self.assertFalse(Tracker().is_team)

    def test_a_swap_the_game_does_not_name_follows_the_plan(self):
        t = Tracker(Rules(drivers=("A", "B")))
        for et, pit in ((0.0, False), (1.0, True), (2.0, True), (3.0, False)):
            t.update(elapsed_s=et, name="You", game_roster=None, in_pit=pit, counting=True, expected="B")
        self.assertEqual((t.name(t.current), t.current_from, t.block_s), ("B", "plan", 0.0))
        self.assertEqual(t.driven, {"a": 3.0})

    def test_the_share_follows_the_names(self):
        t = Tracker(Rules(drivers=("A", "B", "C"), share=(2.0, 1.0, 1.0)))
        t.update(elapsed_s=0.0, name="C", game_roster=["C", "A", "B"], in_pit=False, counting=True, expected=None)
        self.assertEqual(t.weights(), ((1.0, 2.0, 1.0), None))
        self.assertEqual(t.crew(104.0).weights, (1.0, 2.0, 1.0))
        t = Tracker(Rules(drivers=("A", "B"), share=(2.0, 1.0, 1.0)))
        t.update(elapsed_s=0.0, name="A", game_roster=None, in_pit=False, counting=True, expected=None)
        self.assertEqual(t.weights(), (None, "--share does not match the team: driving is shared equally."))

    def test_parse_the_options(self):
        self.assertEqual(teammod.parse_names(" A, B ,,C "), ("A", "B", "C"))
        self.assertEqual(teammod.parse_share("50,25,25"), (50.0, 25.0, 25.0))
        self.assertIsNone(teammod.parse_share(""))
        for bad in ("a,b", "-1,2", "0,0"):
            with self.assertRaises(ValueError):
                teammod.parse_share(bad)


# -- a whole simulated 6-hour race ---------------------------------------------------
def team_race(*, seed=1, minutes=360.0, rules=Rules(max_stint_s=2 * HOUR, min_drive_s=1.5 * HOUR), sim_team=TEAM,
              dt=5.0, lock="A", until=None):
    sim = Simulator(race_minutes=minutes, seed=seed, team=sim_team, exact_pits=True)
    eng, calls = Engineer(log_dir=None, team=rules), PitCalls()
    out = {"blocks": [], "said": [], "swap_takes": {}, "box_takes": {}, "first_team": None, "sim": sim, "eng": eng,
           "notes": set(), "pit_swaps": set()}
    driver, start, locked, state = sim.player.driver, 0.0, False, None
    while not sim.finished and not (until and until(sim, state)):
        sim.step(dt)
        state = eng.update(sim.snapshot())
        sim.follow(eng.orders)
        if lock and not locked and state["plans"]:
            eng.select_plan(lock)
            locked = True
        if out["first_team"] is None and state["team"] and state["team"]["plan"]:
            out["first_team"] = state["team"]
        out["said"] += calls.update(state)
        ns = state["next_stop"]
        if ns["phase"] == "box" and ns["take"]:
            out["box_takes"][ns["lap"]] = ns["take"]
        if ns["phase"] == "pit" and ns["take"] and ns["take"].get("swap_to"):
            out["pit_swaps"].add(ns["take"]["swap_to"])
        if state["team"] and state["team"]["note"]:
            out["notes"].add(state["team"]["note"])
        if sim.player.driver != driver:
            out["blocks"].append((driver, sim.t - start))
            driver, start = sim.player.driver, sim.t
    out["blocks"].append((driver, sim.t - start))
    out["state"] = state
    return out


class SixHourRaceTests(unittest.TestCase):
    """Three drivers, at most 2 hours in the car at a time, at least 1.5 hours each, Plan A locked."""

    @classmethod
    def setUpClass(cls):
        cls.race = team_race()

    def totals(self) -> dict:
        tot = {}
        for d, s in self.race["blocks"]:
            tot[d] = tot.get(d, 0.0) + s
        return tot

    def test_nobody_is_in_the_car_more_than_two_hours(self):
        self.assertGreaterEqual(len(self.race["blocks"]), 4)              # 6 hours, 2 at most: 3 swaps or more
        for name, s in self.race["blocks"]:
            self.assertLessEqual(s, 2 * HOUR, name)

    def test_everyone_drives_the_minimum_and_about_a_third(self):
        tot = self.totals()
        self.assertEqual(set(tot), set(TEAM))
        self.assertGreaterEqual(min(tot.values()), 1.5 * HOUR)
        self.assertLess(max(tot.values()) - min(tot.values()), 0.5 * HOUR)
        self.assertFalse(self.race["notes"])                               # no rule broken on the way

    def test_every_swap_is_hidden_under_a_fuel_stop(self):
        swaps = {lap: t for lap, t in self.race["box_takes"].items() if t["swap_to"]}
        self.assertEqual(len(swaps), len(self.race["blocks"]) - 1)
        for t in swaps.values():
            self.assertEqual(t["swap_extra_s"], 0.0)
            self.assertGreater(t["energy_to_pct"], 50)
        self.assertEqual([t["swap_to"] for _, t in sorted(swaps.items())], [b[0] for b in self.race["blocks"][1:]])
        self.assertEqual(self.race["pit_swaps"], {b[0] for b in self.race["blocks"][1:]})   # pit screen: DRIVER CHANGE

    def test_the_box_call_says_driver_change(self):
        box = [w for w in self.race["said"] if w.startswith("Box this lap.")]
        changes = [w for w in box if "Driver change." in w]
        self.assertEqual(len(changes), len(self.race["blocks"]) - 1)
        for w in changes:
            self.assertTrue(w.startswith("Box this lap. Driver change. Energy to "), w)
        self.assertFalse(any("Driver change" in w for w in self.race["said"] if not w.startswith("Box this lap.")))

    def test_the_driver_table_matches_who_drove(self):
        team = self.race["state"]["team"]
        self.assertEqual((team["roster_from"], team["current_from"]), ("game", "game"))
        tot = self.totals()
        for r in team["drivers"]:
            self.assertAlmostEqual(r["driven_s"], tot[r["name"]], delta=15.0)
        # What was planned at the start came true to within a stint.
        first = {r["name"]: r["planned_s"] for r in self.race["first_team"]["drivers"]}
        for name, s in tot.items():
            self.assertAlmostEqual(first[name], s, delta=0.5 * HOUR)


class TeamEngineerTests(unittest.TestCase):
    def test_solo_is_unchanged(self):
        # The same race with no team, with rules but one driver, and as a "team" of one.
        runs = []
        for sim_team, rules in ((None, None), (None, Rules(max_stint_s=600.0, min_drive_s=60.0)),
                                (("Test Driver",), Rules(drivers=("Test Driver",), max_stint_s=600.0))):
            sim, eng, plans = Simulator(race_minutes=40, seed=3, team=sim_team), Engineer(log_dir=None, team=rules), []
            locked = False
            while not sim.finished:
                sim.step(2.0)
                state = eng.update(sim.snapshot())
                sim.follow(eng.orders)
                if not locked and state["plans"]:
                    eng.select_plan("A")
                    locked = True
                self.assertIsNone(state["team"])
                plans.append(json.dumps([state["plans"], state["guide"]], sort_keys=True))
            runs.append(plans)
        self.assertEqual(runs[0], runs[1])
        self.assertEqual(runs[0], runs[2])

    def test_the_simulator_team_option_is_off_by_default(self):
        plain, team = Simulator(race_minutes=30, seed=4), Simulator(race_minutes=30, seed=4, team=TEAM)
        self.assertNotIn("team_drivers", plain.snapshot().extra)
        self.assertEqual((team.snapshot().extra["team_drivers"], team.snapshot().extra["driver_name"]),
                         (list(TEAM), "Test Driver"))
        for _ in range(1200):                                              # no plan locked: the same race
            plain.step(1.0)
            team.step(1.0)
        self.assertEqual([(c.laps, round(c.lap_frac, 6), c.pit_stops) for c in plain.snapshot().cars],
                         [(c.laps, round(c.lap_frac, 6), c.pit_stops) for c in team.snapshot().cars])
        self.assertEqual(team.player.driver, "Test Driver")                # nobody asked for a swap

    def test_a_team_from_the_options_follows_the_plan(self):
        # The simulated car is not a team car ("You" drives it), so the app cannot see a swap:
        # it takes the plan's swap as made when the car leaves the pits.
        rules = Rules(drivers=("Test Driver", "Test Driver 2"), max_stint_s=40 * 60.0)
        race = team_race(minutes=90, rules=rules, sim_team=None,
                         until=lambda sim, s: bool(s and sim.player.pit_stops >= 1 and not sim.player.in_pit))
        team = race["state"]["team"]
        self.assertEqual(team["roster_from"], "options")
        first = race["box_takes"][min(race["box_takes"])]
        self.assertEqual(team["current"], first["swap_to"] or "Test Driver")
        self.assertEqual(team["current_from"], "plan" if first["swap_to"] else "assumed")
        self.assertAlmostEqual(sum(r["driven_s"] for r in team["drivers"]), race["sim"].t, delta=7.0)

    def test_with_nothing_locked_the_simulated_team_swaps_as_the_screen_recommends(self):
        # The demo team race with no plan locked: the simulated driver does what the screen
        # says (the app hands it the recommended next stop), so the swaps are made and the box
        # call is not repeated lap after lap once a stint is over the maximum.
        rules = Rules(max_stint_s=30 * 60.0)
        sim, eng, calls = Simulator(race_minutes=75, seed=1, team=TEAM[:2]), Engineer(log_dir=None, team=rules), PitCalls()
        box_laps, blocks, driver, start = [], [], sim.player.driver, 0.0
        while not sim.finished:
            sim.step(2.0)
            state = eng.update(sim.snapshot())
            sim.follow(eng.orders)
            sim.advise(state["next_stop"])
            self.assertIsNone(state["guide"])
            box_laps += [state["player"]["lap"] for w in calls.update(state) if w.startswith("Box this lap")]
            if sim.player.driver != driver:
                blocks.append(sim.t - start)
                driver, start = sim.player.driver, sim.t
        self.assertGreaterEqual(len(blocks), 2)                            # it swapped
        for s in blocks + [sim.t - start]:
            self.assertLessEqual(s, 30 * 60.0)
        self.assertEqual(len(box_laps), len(set(box_laps)))
        self.assertFalse([lap for lap in box_laps if lap + 1 in box_laps and lap + 2 in box_laps], box_laps)
        server = (Path(__file__).resolve().parents[1] / "race_engineer" / "server.py").read_text(encoding="utf-8")
        self.assertIn('self.source.advise(state.get("next_stop"), crossover=state.get("crossover"))', server)

    def test_the_simulator_advice_is_only_for_a_team_car(self):
        # No team: the simulated driver still stops when it runs low, whatever the screen says.
        plain, told = Simulator(race_minutes=30, seed=4), Simulator(race_minutes=30, seed=4)
        told.advise({"source": "recommended", "lap": 3, "take": None})
        for _ in range(1200):
            plain.step(1.0)
            told.step(1.0)
        self.assertEqual([(c.laps, round(c.lap_frac, 6), c.pit_stops) for c in plain.snapshot().cars],
                         [(c.laps, round(c.lap_frac, 6), c.pit_stops) for c in told.snapshot().cars])

    def test_the_game_swap_time_is_used(self):
        sim = Simulator(race_minutes=60, seed=2, team=TEAM)
        eng = Engineer(log_dir=None)
        snap = sim.snapshot()
        snap.extra.update(driver_swap_s=45.0, swap_alongside=False)
        state = eng.update(snap)
        pt = state["pit_times"]
        self.assertEqual((pt["driver_swap_s"], pt["driver_swap_source"], pt["swap_with_fuel"],
                          pt["swap_with_fuel_source"]), (45.0, "game", False, "game"))
        state = eng.update(sim.snapshot())
        self.assertEqual((state["pit_times"]["driver_swap_s"], state["pit_times"]["driver_swap_source"]),
                         (20.0, "assumed"))


# -- the voice ------------------------------------------------------------------------
class VoiceTests(unittest.TestCase):
    def state(self, t, take, frac=0.2):
        return {"session": {"elapsed_s": t, "finished": False}, "tyres": None,
                "player": {"id": 1, "lap": 12, "in_pit": False, "finished": False},
                "cars": [{"id": 1, "frac": frac, "cls": "LMGT3"}],
                "next_stop": {"phase": "box", "laps_until": 0, "lap": 12, "take": take, "warning": None}}

    def said(self, take):
        calls = PitCalls()
        return calls.update(self.state(100.0, take)) + calls.update(self.state(103.0, take)) + \
            calls.update(self.state(110.0, take, frac=0.8)) + calls.update(self.state(113.0, take, frac=0.8))

    def test_driver_change_is_said_with_box_this_lap(self):
        take = {"energy_to_pct": 100, "add_l": 47.0, "new_tyres": False, "fuel_ratio": None,
                "swap_to": "Test Driver 2", "rejoin": None}
        self.assertEqual(self.said(take), ["Box this lap. Driver change. Energy to 100 percent. Fuel, 47 litres. "
                                           "Keep These Tyres.", "Box, box. Box this lap."])
        self.assertEqual(self.said(dict(take, swap_to=None)),
                         ["Box this lap. Energy to 100 percent. Fuel, 47 litres. Keep These Tyres.",
                          "Box, box. Box this lap."])


# -- the readers ----------------------------------------------------------------------
def menu_item(name, texts, current):
    return {"name": name, "currentSetting": current, "default": 0, "settings": [{"text": t} for t in texts]}


class LmuReaderTests(unittest.TestCase):
    def test_the_driver_item(self):
        solo = json.loads((DATA / "lmu_pit_menu_gt3.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(lmu.parse_pit_drivers(solo), {"drivers": ["Test Driver"], "next": "Test Driver"})
        team = [menu_item("FUEL RATIO:", ["0.95", "0.96"], 1), menu_item("DRIVER:", list(TEAM), 1)]
        self.assertEqual(lmu.parse_pit_drivers(team), {"drivers": list(TEAM), "next": "Test Driver 2"})
        self.assertEqual(lmu.parse_pit_drivers({"pitMenu": {"pitMenu": team}})["drivers"], list(TEAM))
        self.assertEqual(lmu.parse_pit_drivers([menu_item("DRIVER:", list(TEAM), 9)])["next"], None)
        for nonsense in (None, [], {}, "x", [menu_item("FUEL:", ["1 L"], 0)], [menu_item("DRIVER:", [], 0)],
                         [{"name": "DRIVER:", "settings": "nobody"}]):
            self.assertIsNone(lmu.parse_pit_drivers(nonsense), nonsense)

    def test_the_swap_time_in_the_estimate(self):
        self.assertIsNone(lmu.parse_menu_swap({"fuel": 5.68, "tires": 0.0, "total": 6.15, "ve": 6.15}))
        self.assertIsNone(lmu.parse_menu_swap({"driverSwap": 0.0, "total": 6.15}))         # no swap set
        along = {"driverSwap": 25.0, "fuel": 5.68, "tires": 0.0, "total": 25.0, "ve": 6.15}
        self.assertEqual(lmu.parse_menu_swap(along), {"driver_swap_s": 25.0, "swap_alongside": True})
        on_top = dict(along, total=31.15)
        self.assertEqual(lmu.parse_menu_swap(on_top), {"driver_swap_s": 25.0, "swap_alongside": False})
        self.assertEqual(lmu.parse_menu_swap(dict(along, total=40.0))["swap_alongside"], None)
        self.assertEqual(lmu.parse_menu_swap({"driverSwap": 25.0})["swap_alongside"], None)
        for nonsense in (None, [], {"driverSwap": "soon"}, {"driverSwap": True}, {"driverSwap": 9999.0}):
            self.assertIsNone(lmu.parse_menu_swap(nonsense), nonsense)


TEAM_MENU = [menu_item("DRIVER:", list(TEAM), 1), menu_item("VIRTUAL ENERGY:", ["100% 33 laps"], 0),
             menu_item("FUEL RATIO:", ["0.96", "1.20"], 0)]
ESTIMATE = {"driverSwap": 25.0, "fuel": 5.68, "tires": 0.0, "total": 25.0, "ve": 6.15}


class PathCountingApi:
    """A stand-in for the game's web API that counts the GETs for each path."""

    def __init__(self, pages):
        fake = self
        self.paths, self.methods = [], set()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                fake.paths.append(self.path)
                fake.methods.add(self.command)
                body = json.dumps(pages.get(self.path)).encode()
                self.send_response(200 if self.path in pages else 404)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@unittest.skipUnless(sys.platform == "win32", "the game and its shared memory are Windows only")
class LmuWebApiTests(unittest.TestCase):
    def setUp(self):
        self.api = PathCountingApi({**lmu_tests.WEB_API_PAGES, "/rest/strategy/pitstop-estimate": ESTIMATE,
                                    "/rest/garage/PitMenu/receivePitMenu": TEAM_MENU})
        self.addCleanup(self.api.close)

    def wait(self, src, keys):
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and not set(keys) <= set(src._api.values()):
            time.sleep(0.05)
        self.assertLessEqual(set(keys), set(src._api.values()))

    def test_the_team_and_the_swap_time_reach_the_snapshot_with_one_get_a_path(self):
        game = lmu_tests.FakeGame(f"RaceEngineerTest_team_{os.getpid()}_{id(self)}")
        self.addCleanup(game.close)
        me, tele = game.add_car(7, b"Test Driver", b"McLaren Custom Team 2025 #397", b"GT3", 1, player=True)
        tele.mFuel, tele.mFuelCapacity, tele.mVirtualEnergy = 60.0, 100.0, 0.80
        game.place_car(me, 600.0, 3)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src = lmu.LmuSource(cache_dir=tmp.name, map_name=game.name, web_api_port=self.api.port)
        self.addCleanup(src.close)
        game.publish(500.0)
        first = src.poll()
        for key in ("team_drivers", "pit_menu_driver", "driver_swap_s", "swap_alongside"):
            self.assertIsNone(first.extra[key])
        self.assertEqual(first.extra["driver_name"], "Test Driver")
        self.wait(src, ("pit_drivers", "menu_swap", "pit_menu", "menu_stop_s"))
        s = src.poll()
        self.assertEqual((s.extra["team_drivers"], s.extra["pit_menu_driver"]), (list(TEAM), "Test Driver 2"))
        self.assertEqual((s.extra["driver_swap_s"], s.extra["swap_alongside"]), (25.0, True))
        self.assertEqual(s.extra["pit_menu_stop_s"], 25.0)
        # Two values from each of the two answers, one GET each a round (the round is over: the
        # thread waits 5 s before the next).
        src.close()
        src._api.join(timeout=5.0)
        self.assertEqual(self.api.paths.count("/rest/garage/UIScreen/RepairAndRefuel"), 1)
        # The estimate is asked for before the pit menu in a round, so a round that was under way
        # when the source was closed (a wake from a new session or the pit lane, on a busy PC) may
        # have asked for the estimate and stopped there: one more, never fewer, never two more.
        estimates = self.api.paths.count("/rest/strategy/pitstop-estimate")
        menus = self.api.paths.count("/rest/garage/PitMenu/receivePitMenu")
        self.assertIn(estimates - menus, (0, 1))
        self.assertEqual(self.api.methods, {"GET"})                         # it only ever reads

        state = Engineer(log_dir=None, team=Rules(max_stint_s=2 * HOUR)).update(s)
        team = state["team"]
        self.assertEqual((team["roster_from"], team["current"], team["menu_driver"]),
                         ("game", "Test Driver", "Test Driver 2"))
        self.assertEqual([r["name"] for r in team["drivers"]], list(TEAM))
        self.assertEqual((state["pit_times"]["driver_swap_s"], state["pit_times"]["driver_swap_source"]),
                         (25.0, "game"))


# -- the pages and the options -----------------------------------------------------------
class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        race = team_race(minutes=60, rules=Rules(max_stint_s=30 * 60.0),
                         until=lambda sim, s: bool(s and s["team"] and s["team"]["plan"] and s["guide"]))
        cls.state = race["state"]

    def test_the_main_page_lists_the_swaps_and_the_driver_table(self):
        self.assertIn("'Lap ' + x.lap + ': swap to ' +\n        x.swap_to", self.main)
        self.assertIn('id="team-panel"', self.main)
        self.assertIn("<th>Driven</th><th>Planned</th>", self.main)
        self.assertIn("bits.unshift('Driver change: ' + t.swap_to)", self.main)

    def test_the_pit_screen_says_driver_change_big(self):
        self.assertIn('<div id="c-swap"></div>', self.pit)
        self.assertIn("document.createTextNode('DRIVER CHANGE')", self.pit)
        self.assertIn("swapTo = n.source === 'locked' && n.take ? n.take.swap_to : null", self.pit)

    def test_every_team_field_the_pages_read_is_sent(self):
        team = self.state["team"]
        body = self.main[self.main.index("function drawTeam"):self.main.index("let altId")]
        for key in set(re.findall(r"\bt\.([a-z_]+)\b", body)):
            self.assertIn(key, team)
        for key in set(re.findall(r"\br\.([a-z_]+)\b", body)):
            self.assertIn(key, team["drivers"][0])
        for key in set(re.findall(r"\bp\.([a-z_]+)\b", body)):
            self.assertIn(key, team["plan"])
        for key in set(re.findall(r"\bpt\.([a-z_]+)\b", body)):
            self.assertIn(key, self.state["pit_times"])
        for key in re.findall(r"s\.team\.([a-z_]+)", self.pit):
            self.assertIn(key, team)
        stop = self.state["plans"][0]["stops"][0]
        for key in ("swap_to", "swap_extra_s"):
            self.assertIn(key, stop)
        for key in ("drivers", "drivers_note"):
            self.assertIn(key, self.state["plans"][0])

    def test_the_options(self):
        run = [sys.executable, str(ROOT / "run.py")]
        out = subprocess.run(run + ["--help"], capture_output=True, text=True, timeout=60, cwd=ROOT)
        for opt in ("--drivers", "--max-stint-min", "--min-drive-min", "--share"):
            self.assertIn(opt, out.stdout)
        bad = subprocess.run(run + ["--share", "a,b"], capture_output=True, text=True, timeout=60, cwd=ROOT)
        self.assertEqual(bad.returncode, 2)
        self.assertIn("--share needs numbers", bad.stderr)


if __name__ == "__main__":
    unittest.main()
