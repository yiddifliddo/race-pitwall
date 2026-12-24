"""Checks for the maths the driver relies on. Run: python -m unittest discover tests"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import history, strategist
from race_engineer.engineer import Engineer, laps_words
from race_engineer.fuel import UsageTracker, plan
from race_engineer.incidents import IncidentDetector
from race_engineer.model import CarSnap, Snapshot, SourceNotReady
from race_engineer.pitcalls import PitCalls
from race_engineer.plans import RESERVE_LAPS, Assumptions, build_plans, follow_plan
from race_engineer.simulator import Simulator
from race_engineer.tyres import TyreTracker


def drive(tracker, laps, per_lap, start, pit_on=None, refill_to=None):
    """Feed a tracker `laps` laps in 10 steps each, optionally pitting on one lap."""
    amount = start
    for lap in range(laps):
        for step in range(10):
            in_pit = pit_on == lap and step >= 8
            tracker.update(lap, step / 10, amount, in_pit)
            amount -= per_lap / 10
        if pit_on == lap and refill_to is not None:
            amount = refill_to
    return amount


def drive_laps(tracker, used_each_lap, start=90.0, counts=None):
    """Feed a tracker one whole lap per entry of `used_each_lap`, then the first sighting of the next lap."""
    amount = start
    for lap, used in enumerate(used_each_lap):
        for step in range(10):
            tracker.update(lap, step / 10, amount - used * step / 10, False, counts[lap] if counts else True)
        amount -= used
    tracker.update(len(used_each_lap), 0.0, amount, False)


class UsageTrackerTests(unittest.TestCase):
    def test_burn_rate_comes_from_clean_laps(self):
        t = UsageTracker()
        drive(t, 6, 3.5, 90.0)
        self.assertAlmostEqual(t.per_lap, 3.5, places=6)
        self.assertFalse(t.provisional)

    def test_one_freak_lap_does_not_move_the_rate(self):
        t = UsageTracker()
        drive_laps(t, [3.0, 3.1, 2.9, 9.0])              # the last lap: a crash, or a lap in the wrong gear
        self.assertAlmostEqual(t.per_lap, 3.05, places=6)
        t = UsageTracker()
        drive_laps(t, [3.0, 3.1, 9.0, 2.9, 3.0])
        self.assertAlmostEqual(t.per_lap, 3.0, places=6)  # still one of the five laps kept, and outvoted

    def test_with_one_or_two_laps_there_is_nothing_to_vote_the_freak_out(self):
        one, two = UsageTracker(), UsageTracker()
        drive_laps(one, [9.0])
        self.assertAlmostEqual(one.per_lap, 9.0, places=6)           # all there is: it shows
        drive_laps(two, [9.0, 3.0])
        self.assertAlmostEqual(two.per_lap, 6.0, places=6)           # half-way: the mean of the two
        self.assertEqual((len(one.samples), len(two.samples)), (1, 2))

    def test_a_lap_that_does_not_count_is_measured_but_sets_no_rate(self):
        t = UsageTracker()
        drive_laps(t, [5.0], counts=[False])                          # an opening lap
        self.assertEqual(list(t.samples), [])
        self.assertAlmostEqual(t.last_lap_used, 5.0, places=6)
        self.assertTrue(t.provisional)
        t = UsageTracker()
        drive_laps(t, [5.0, 3.0], counts=[False, True])
        self.assertAlmostEqual(t.per_lap, 3.0, places=6)

    def test_fuel_used_before_the_lap_starts_is_not_part_of_it(self):
        # A rolling start: the car is held at the start of lap 1 while it runs the formation lap,
        # burning fuel. That fuel must not be charged to the lap.
        t = UsageTracker()
        for i in range(51):
            t.update(0, 0.0, 96.0 - 0.012 * i, False, False)
        for step in range(1, 6):
            t.update(0, step / 10, 95.4 - 0.3 * step, False, False)
        self.assertAlmostEqual(t.per_lap, 3.0, places=6)              # not (0.6 + 1.5) / 0.5 = 4.2
        # The same when the formation lap shows as real progress and the green flag as going back to zero.
        t = UsageTracker()
        for step in range(5, 10):
            t.update(0, step / 10, 96.0 - 0.1 * step, False, False)
        for step in range(0, 6):
            t.update(0, step / 10, 95.0 - 0.3 * step, False, False)
        self.assertAlmostEqual(t.per_lap, 3.0, places=6)
        for step in range(6, 10):
            t.update(0, step / 10, 95.0 - 0.3 * step, False, False)
        t.update(1, 0.0, 92.0, False)
        self.assertAlmostEqual(t.last_lap_used, 3.0, places=6)
        self.assertEqual(list(t.samples), [])

    def test_no_live_estimate_when_asked_for_none(self):
        t = UsageTracker(live_estimate=False)
        for step in range(6):
            t.update(0, step / 10, 100.0 - 2.0 * step, False)
        self.assertIsNone(t.per_lap)

    def test_pit_and_refuel_laps_are_ignored(self):
        t = UsageTracker()
        drive(t, 8, 3.0, 60.0, pit_on=3, refill_to=90.0)
        self.assertAlmostEqual(t.per_lap, 3.0, places=6)
        self.assertTrue(all(abs(s - 3.0) < 1e-6 for s in t.samples))

    def test_provisional_rate_before_first_full_lap(self):
        t = UsageTracker()
        for step in range(6):
            t.update(0, step / 10, 90.0 - 0.4 * step, False)
        self.assertTrue(t.provisional)
        self.assertAlmostEqual(t.per_lap, 4.0, places=6)


class PlanTests(unittest.TestCase):
    def test_enough_fuel_to_finish(self):
        # 20 min left at 100 s laps from the line: 12 laps. 50 L at 3 L/lap = 16.7 laps.
        p = plan(time_left_s=1200, avg_lap_s=100, lap_frac=0.0, fuel_l=50, fuel_per_lap=3.0, capacity_l=90)
        self.assertEqual(p["status"], "ok")
        self.assertAlmostEqual(p["laps_to_finish"], 12.0)
        self.assertAlmostEqual(p["fuel_to_finish_l"], 36.0)
        self.assertAlmostEqual(p["fuel_delta_l"], 14.0)

    def test_short_on_fuel_gives_pit_window(self):
        # 12 laps to go, 15 L at 3 L/lap = 5 laps: pit within 5 laps, one stop.
        p = plan(time_left_s=1200, avg_lap_s=100, lap_frac=0.0, fuel_l=15, fuel_per_lap=3.0, capacity_l=90)
        self.assertEqual(p["status"], "short")
        self.assertEqual(p["pit_in_laps"], 5)
        self.assertEqual(p["stops_needed"], 1)

    def test_energy_can_be_the_limit(self):
        p = plan(time_left_s=3600, avg_lap_s=100, lap_frac=0.5, fuel_l=80, fuel_per_lap=3.0, capacity_l=90,
                 energy_pct=20.0, energy_per_lap=8.0)
        self.assertEqual(p["limiting"], "energy")
        self.assertAlmostEqual(p["laps_left"], 2.5)
        self.assertEqual(p["pit_in_laps"], 3)   # end of this lap, +1, +2

    def test_no_burn_rate_yet(self):
        p = plan(time_left_s=3600, avg_lap_s=None, lap_frac=0.1, fuel_l=80, fuel_per_lap=None, capacity_l=90)
        self.assertEqual(p["status"], "unknown")

    def test_last_lap_has_only_the_rest_of_the_lap_to_go(self):
        p = plan(time_left_s=10, avg_lap_s=100, lap_frac=0.6, fuel_l=50, fuel_per_lap=3.0, capacity_l=90)
        self.assertAlmostEqual(p["laps_to_finish"], 0.4)

    def test_whole_laps_can_be_given_by_the_caller(self):
        # The engineer works the count out itself (lap profile, the leader, a steady answer).
        p = plan(time_left_s=1, avg_lap_s=None, lap_frac=0.25, fuel_l=50, fuel_per_lap=3.0, capacity_l=90, laps_after=3)
        self.assertAlmostEqual(p["laps_to_finish"], 3.75)
        self.assertAlmostEqual(p["fuel_to_finish_l"], 11.25)


class PlansTests(unittest.TestCase):
    base = dict(current_lap=10, lap_frac=0.0, laps_to_finish=30.0, fuel_l=30.0, fuel_per_lap=3.0, capacity_l=90.0)

    def test_run_long_and_pit_now(self):
        plans = build_plans(**self.base)
        by = {p["key"]: p for p in plans}
        self.assertEqual([p["id"] for p in plans], list("ABC")[:len(plans)])
        # 30 L = 10 laps: the end of lap 19 is reached with nothing in hand, so the latest stop
        # with a reserve is the end of lap 18; then 21 laps to go fits one tank.
        self.assertEqual(by["long"]["stops"][0]["lap"], 18)
        self.assertEqual(by["long"]["stop_count"], 1)
        self.assertEqual(by["now"]["stops"][0]["lap"], 10)

    def test_every_plan_covers_the_distance(self):
        for p in build_plans(**self.base, energy_pct=60.0, energy_per_lap=7.0):
            fuel, done = self.base["fuel_l"], 0.0
            k = 1 - p["save_pct"] / 100
            for s in p["stops"]:
                fuel -= s["in_laps"] * 3.0 * k
                self.assertGreaterEqual(fuel, -1e-6, p["name"])
                fuel += s["add_l"]
                self.assertLessEqual(fuel, 90.0 + 0.06)
                done += s["in_laps"]
            self.assertGreaterEqual(fuel + 0.06, (30.0 - done) * 3.0 * k, p["name"])

    def test_no_stop_needed(self):
        plans = build_plans(current_lap=40, lap_frac=0.2, laps_to_finish=5.8, fuel_l=40.0, fuel_per_lap=3.0, capacity_l=90.0)
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["stop_count"], 0)

    def test_saving_can_remove_a_stop(self):
        # 31 laps needs 93 L + margin; tank 90: a few % of saving avoids a second stop.
        plans = build_plans(current_lap=1, lap_frac=0.0, laps_to_finish=61.0, fuel_l=90.0, fuel_per_lap=3.0, capacity_l=90.0)
        save = next(p for p in plans if p["key"] == "save")
        long = next(p for p in plans if p["key"] == "long")
        self.assertLess(save["stop_count"], long["stop_count"])
        self.assertGreater(save["save_pct"], 0)

    def test_tyres_changed_only_when_needed_and_limited_by_sets(self):
        kw = dict(current_lap=1, lap_frac=0.0, laps_to_finish=85.0, fuel_l=90.0, fuel_per_lap=3.0, capacity_l=90.0,
                  tyre_tread=100.0, tyre_rate=1.5, tyre_threshold=25.0)
        long = build_plans(**kw, tyre_sets_left=5)[0]
        # 1.5%/lap: a set lasts 50 laps; stints of 30, 30 and 25 laps mean a change at both stops.
        self.assertTrue(all(s["new_tyres"] for s in long["stops"]))
        self.assertFalse(long["tyre_risk"])
        none_left = build_plans(**kw, tyre_sets_left=0)[0]
        self.assertTrue(all(not s["new_tyres"] for s in none_left["stops"]))
        self.assertTrue(none_left["tyre_risk"])

    def test_time_stopped_follows_the_games_own_estimate(self):
        # max(hose + fuel time, energy time), plus tyres on top; no fuel, no hose time.
        game = Assumptions(pit_lane_loss_s=0.0, stationary_s=2.0, refuel_l_per_s=4.0, energy_pct_per_s=2.5,
                           tyre_change_s=12.0)
        race = dict(current_lap=10, lap_frac=0.0, laps_to_finish=30.0, capacity_l=90.0, assume=game)
        fuel_only = build_plans(**race, fuel_l=30.0, fuel_per_lap=3.0)[0]["stops"][0]
        self.assertEqual(fuel_only["add_l"], 64.5)
        self.assertEqual(fuel_only["est_stop_s"], round(2.0 + 64.5 / 4.0))
        # Fuel is the longer job: the energy goes in alongside and adds nothing.
        both = build_plans(**race, fuel_l=30.0, fuel_per_lap=3.0, energy_pct=60.0, energy_per_lap=2.0)[0]["stops"][0]
        self.assertEqual((both["add_l"], both["energy_to_pct"]), (64.5, 45))     # stop on lap 18: 42% in, 45% wanted
        self.assertEqual(both["est_stop_s"], round(2.0 + 64.5 / 4.0))
        # Energy only: 4 to 70% at 2.5% a second (stop on lap 13, a lap in hand), and no 2 s for a
        # hose that is never fitted.
        energy_only = build_plans(**dict(race, laps_to_finish=20.0), fuel_l=80.0, fuel_per_lap=2.0,
                                  energy_pct=20.0, energy_per_lap=4.0)[0]["stops"][0]
        self.assertEqual((energy_only["lap"], energy_only["add_l"], energy_only["energy_to_pct"]), (13, 0.0, 70))
        self.assertEqual(energy_only["est_stop_s"], round(66 / 2.5))
        # Tyres are not changed while refuelling: their time comes on top.
        with_tyres = build_plans(**race, fuel_l=30.0, fuel_per_lap=3.0, tyre_tread=60.0, tyre_rate=1.5,
                                 tyre_sets_left=2)[0]["stops"][0]
        self.assertTrue(with_tyres["new_tyres"])
        self.assertEqual(with_tyres["est_stop_s"], round(2.0 + 64.5 / 4.0 + 12.0))

    tyre_race = dict(current_lap=10, lap_frac=0.0, laps_to_finish=20.0, fuel_l=80.0, fuel_per_lap=3.0,
                     capacity_l=90.0, tyre_tread=40.0, tyre_rate=1.0, tyre_threshold=25.0)

    def test_a_stop_for_tyres_is_offered_when_the_fuel_lasts_but_the_tyres_do_not(self):
        plans = build_plans(**self.tyre_race, tyre_sets_left=1)
        self.assertEqual([(p["id"], p["key"], p["stop_count"], p["tyre_risk"]) for p in plans],
                         [("A", "long", 0, True), ("B", "tyres", 1, False)])
        stop = plans[1]["stops"][0]
        # 15% in hand at 1% a lap: the end of lap 24 is the last time past the pits above the limit.
        self.assertEqual((stop["lap"], stop["new_tyres"]), (24, True))
        self.assertEqual(plans[1]["name"], "Stop for tyres")
        self.assertGreater(plans[1]["est_time_cost_s"], plans[0]["est_time_cost_s"])
        # Already past the limit: the stop is this lap.
        worn = build_plans(**dict(self.tyre_race, tyre_tread=24.0), tyre_sets_left=1)
        self.assertEqual(worn[1]["stops"][0]["lap"], 10)

    def test_no_stop_for_tyres_without_a_set_to_fit_or_a_need(self):
        self.assertEqual(len(build_plans(**self.tyre_race, tyre_sets_left=0)), 1)
        self.assertTrue(build_plans(**self.tyre_race, tyre_sets_left=0)[0]["tyre_risk"])
        fine = build_plans(**dict(self.tyre_race, tyre_rate=0.5), tyre_sets_left=1)
        self.assertEqual([(p["key"], p["tyre_risk"]) for p in fine], [("long", False)])
        last_lap = build_plans(**dict(self.tyre_race, laps_to_finish=1.0, tyre_tread=24.0), tyre_sets_left=1)
        self.assertEqual(len(last_lap), 1)                 # no pit lane left to visit

    def test_a_committed_stop_for_tyres_is_made_though_the_fuel_would_last(self):
        kept = follow_plan(stop_lap=24, fresh_tyres=True, **self.tyre_race, tyre_sets_left=1)
        self.assertEqual([(s["lap"], s["new_tyres"]) for s in kept["stops"]], [(24, True)])
        self.assertEqual(follow_plan(stop_lap=24, **self.tyre_race, tyre_sets_left=1)["stops"], [])


class FinalRepairTests(unittest.TestCase):
    """Faults found after the first real race, each checked against what it once did."""

    def test_a_stop_is_never_planned_with_nothing_in_hand(self):
        # 42.07 L at 3 L a lap is 14.02 laps: the end of lap 23 was planned with 0.02 laps in
        # hand, which a lap-to-lap burn varying by 2% loses.
        race = dict(current_lap=10, lap_frac=0.0, laps_to_finish=30.0, fuel_l=42.07, fuel_per_lap=3.0, capacity_l=90.0)
        for p in build_plans(**race):
            reach = race["fuel_l"] / (3.0 * (1 - p["save_pct"] / 100))
            self.assertLessEqual(p["stops"][0]["in_laps"], reach - RESERVE_LAPS + 0.05, p["name"])
        self.assertEqual(build_plans(**race)[0]["stops"][0]["lap"], 22)
        self.assertIsNone(follow_plan(stop_lap=23, **race), "lap 23 has no reserve")
        self.assertEqual(follow_plan(stop_lap=22, **race)["stops"][0]["lap"], 22)
        # Every stint after a stop keeps the reserve too: full tank 90 L = 30 laps, run at most 29.
        long = build_plans(current_lap=1, lap_frac=0.0, laps_to_finish=95.0, fuel_l=90.0, fuel_per_lap=3.0,
                           capacity_l=90.0)[0]
        self.assertTrue(all(s["in_laps"] <= 30.0 - RESERVE_LAPS for s in long["stops"]))

    def test_a_long_race_still_gets_plans(self):
        # Watkins Glen GT3 figures: 2.844 L and 3.018% a lap, 110 s laps. Over 13 stops the
        # plans used to give up, so a 24-hour race had no plan and no calls for most of it.
        laps = 24 * 3600 / 110
        plans = build_plans(current_lap=2, lap_frac=0.0, laps_to_finish=laps, fuel_l=90.0, fuel_per_lap=2.844,
                            capacity_l=100.0, energy_pct=95.0, energy_per_lap=3.018)
        self.assertTrue(plans)
        self.assertGreater(plans[0]["stop_count"], 20)

    def test_energy_alone_does_not_crash_the_fuel_sums(self):
        # A fuel reading that stops falling while the energy still falls: no fuel rate, an energy one.
        out = plan(time_left_s=1000, avg_lap_s=100, lap_frac=0.5, fuel_l=50.0, fuel_per_lap=None, capacity_l=100.0,
                   energy_pct=90.0, energy_per_lap=3.0)
        self.assertEqual((out["laps_left"], out["limiting"], out["laps_to_finish"]), (30.0, "energy", None))
        sim, eng = Simulator(race_minutes=30, seed=2), Engineer(log_dir=None)
        for _ in range(120):
            sim.step(2.0)
            snap = sim.snapshot()
            snap.fuel_l = 50.0
            state = eng.update(snap)                     # raised TypeError on every update from 106 s
        self.assertIsNone(state["player"]["fuel_per_lap"])
        self.assertIsNotNone(state["player"]["energy_per_lap"])

    def test_box_now_headline_when_the_car_cannot_do_another_lap(self):
        # Nothing locked, a driver who never pits: once the car cannot get round to the pits
        # again there are no plans, and the headline said "need one clean lap".
        sim, eng = Simulator(race_minutes=60, seed=1), Engineer(log_dir=None)
        sim.player.laps_left = lambda: 99.0               # the simulated driver never thinks it needs to pit
        state = None
        while sim.player.laps < 13 or sim.player.frac < 0.2:          # lap 14, a fifth of the way round
            sim.step(1.0)
            state = eng.update(sim.snapshot())
            sim.follow({"stop_lap": 10 ** 6, "take": None, "fuel_target": None})
        self.assertEqual(state["plans"], [])
        self.assertEqual((state["next_stop"]["phase"], state["next_stop"]["laps_until"]), ("box", None))
        self.assertEqual(state["call"]["headline"], "BOX NOW")
        self.assertIn("to complete another lap", state["next_stop"]["warning"])

    def test_a_locked_saving_plan_says_to_keep_saving_once_on_target(self):
        # "Save to cut a stop" with no stop: once the burn met the target, the guide said
        # "Run to the finish on what you have", and the car would not have made it unsaved.
        sim, eng = Simulator(race_minutes=23, seed=1), Engineer(log_dir=None)
        locked, state = False, None
        while not sim.finished:
            sim.step(0.5)
            state = eng.update(sim.snapshot())
            sim.follow(eng.orders)
            if not locked and state["player"]["lap"] >= 2:
                save = next((p for p in state["plans"] if p["key"] == "save"), None)
                if save:
                    eng.select_plan(save["id"])
                    locked = True
            if locked and state["player"]["lap"] >= 4:
                break
        g = state["guide"]
        self.assertEqual(g["phase"], "done")
        self.assertLessEqual(g["save"]["still_to_find_pct"], 0.2)      # on target: the case that went wrong
        self.assertEqual(g["sub"], f"No stop if you use {g['save']['fuel_target']:.2f} L a lap or less.")
        self.assertEqual(state["next_stop"]["save"]["fuel_target"], g["save"]["fuel_target"])


class TyreTrackerTests(unittest.TestCase):
    def test_wear_rate_sets_and_laps_left(self):
        t = TyreTracker(allocation_sets=3, threshold_pct=25.0)
        tread = [100.0, 100.0, 100.0, 100.0]
        rates = [2.0, 1.5, 1.0, 1.0]
        for lap in range(6):
            for step in range(10):
                t.update(lap, step / 10, tread, False)
                tread = [a - r / 10 for a, r in zip(tread, rates)]
        self.assertAlmostEqual(t.per_lap[0], 2.0, places=6)
        self.assertEqual(t.state()["worst_wheel"], "FL")
        self.assertAlmostEqual(t.laps_left(), (t.tread[0] - 25.0) / 2.0, places=6)
        self.assertEqual(t.sets_left, 2)
        t.update(6, 0.0, [100.0] * 4, True)       # new set fitted in the pits
        self.assertEqual(t.sets_used, 2)
        self.assertEqual(t.sets_left, 1)

    def test_a_stop_for_some_corners_counts_only_the_tyres_changed(self):
        # "Front Mediums. Keep Rears." is two new tyres: half a set, as the Race Day Brief plans it.
        t = TyreTracker(allocation_sets=3, threshold_pct=25.0)
        t.update(0, 0.0, [90.0, 91.0, 90.0, 91.0], False)
        self.assertEqual((t.sets_left, t.tyres_left), (2, 8))
        t.update(1, 0.0, [100.0, 100.0, 90.0, 91.0], True)   # the fronts only
        self.assertEqual((t.sets_used, t.tyres_fitted, t.tyres_left, t.sets_left), (2, 2, 6, 1))
        t.update(2, 0.0, [99.0, 99.0, 100.0, 100.0], True)   # then the rears: one whole set between them
        self.assertEqual((t.sets_used, t.tyres_fitted, t.tyres_left, t.sets_left), (3, 4, 4, 1))
        self.assertEqual(t.state()["tyres_fitted"], 4)
        t.update(3, 0.0, [80.0] * 4, False)
        t.update(4, 0.0, [100.0] * 4, True)                  # all four: the last set
        self.assertEqual((t.tyres_left, t.sets_left), (0, 0))
        # The game's own count of new tyres beats counting.
        t.new_tyres_left = 6
        self.assertEqual((t.tyres_left, t.sets_left), (6, 1))
        self.assertIsNone(TyreTracker().tyres_left)

    def test_part_of_a_lap_gives_no_wear_rate(self):
        # A spin a third of the way round lap 1 takes 8% off one tyre. Read as a rate that is a
        # tyre with three laps left; it is nothing of the kind.
        t = TyreTracker()
        for step in range(8):
            t.update(0, step / 10, [99.0, 99.0, 99.0, 99.0 if step < 3 else 91.0], False)
        self.assertEqual(t.per_lap, [None] * 4)
        self.assertIsNone(t.laps_left())
        self.assertIsNone(t.state()["laps_left"])
        self.assertEqual(t.state()["failed"], [])


def snap(t, speed, in_pit=False, frac=0.4, my_speed=200.0, field=(), **extra):
    """The player (car 0), one other car (car 1), and any more cars as (speed, in pit) pairs."""
    car = CarSnap(id=1, number="51", driver="Test", cls="LMGT3", place=2, laps=3, lap_frac=frac,
                  x=10.0, y=20.0, speed_kph=speed, in_pit=in_pit)
    me = CarSnap(id=0, number="94", driver="You", cls="Hypercar", place=1, laps=3, lap_frac=0.1,
                 x=0.0, y=0.0, speed_kph=my_speed, in_pit=False)
    more = [CarSnap(id=10 + i, number=str(10 + i), driver=f"Car {10 + i}", cls="LMGT3", place=3 + i, laps=3,
                    lap_frac=0.5 + 0.01 * i, x=30.0 + i, y=40.0, speed_kph=kph, in_pit=pit)
            for i, (kph, pit) in enumerate(field)]
    return Snapshot(elapsed_s=t, time_left_s=3600 - t, flag="green", yellow_sectors=[False] * 3,
                    cars=[me, car, *more], player_id=0, fuel_l=50, fuel_capacity_l=90, energy_pct=None,
                    track_name="T", track_length_m=5000, extra=extra)


class IncidentTests(unittest.TestCase):
    def test_stopped_car_is_logged_once_with_location_and_duration(self):
        d = IncidentDetector()
        for t in range(100, 112):
            d.update(snap(t, 0.0))
        d.update(snap(112, 150.0))
        self.assertEqual(len(d.incidents), 1)
        inc = d.incidents[0]
        self.assertEqual((inc["number"], inc["sector"], inc["x"], inc["y"]), ("51", 2, 10.0, 20.0))
        self.assertFalse(inc["open"])
        self.assertAlmostEqual(inc["duration_s"], 11.0)

    def test_brief_slowdown_and_pit_stops_are_not_incidents(self):
        d = IncidentDetector()
        d.update(snap(100, 10.0)); d.update(snap(101, 10.0)); d.update(snap(102, 180.0))
        for t in range(200, 240):
            d.update(snap(t, 0.0, in_pit=True))
        self.assertEqual(d.incidents, [])

    def test_standing_start_is_ignored(self):
        d = IncidentDetector()
        for t in range(0, 15):
            d.update(snap(t, 0.0))
        self.assertEqual(d.incidents, [])

    def test_the_players_own_car_is_never_an_incident(self):
        # The driver knows they spun: it is not news, and it is not a place to warn them about.
        d = IncidentDetector()
        for t in range(100, 130):
            d.update(snap(t, 180.0, my_speed=0.0))
        self.assertEqual(d.incidents, [])
        self.assertEqual(d.hot_spots(), [])
        # Through the whole app as well: nothing on the screen, nothing in the count.
        eng = Engineer(log_dir=None)
        for t in range(100, 130):
            state = eng.update(snap(t, 180.0, my_speed=0.0))
        self.assertEqual((state["incidents"], state["incident_count"], state["hot_spots"]), ([], 0, []))

    def test_the_players_spin_does_not_make_a_hot_spot_of_someone_elses(self):
        d = IncidentDetector()
        for t in range(100, 110):                    # another car stops 10% round the lap...
            d.update(snap(t, 0.0, frac=0.1))
        d.update(snap(110, 150.0, frac=0.1))
        for t in range(200, 210):                    # ...and later the player stops in the same place
            d.update(snap(t, 150.0, frac=0.1, my_speed=0.0))
        self.assertEqual(len(d.incidents), 1)
        self.assertEqual(d.hot_spots(), [])          # one car once is not a pattern
        for t in range(300, 310):                    # the other car again, same place: that is one
            d.update(snap(t, 0.0, frac=0.1))
        self.assertEqual([h["count"] for h in d.hot_spots()], [2])

    def test_a_field_going_slowly_together_is_not_a_set_of_incidents(self):
        # A grid, a formation lap, the pack held up under a full-course yellow: the source may not say so.
        d = IncidentDetector()
        crawl = [(20.0, False)] * 9
        for t in range(100, 160):
            d.update(snap(t, 15.0, my_speed=30.0, field=crawl))
        self.assertEqual(d.incidents, [])
        # Racing starts and one car is left behind, stopped: timed from when the others got going.
        racing = [(190.0, False)] * 9
        for t in range(160, 162):
            d.update(snap(t, 0.0, field=racing))
        self.assertEqual(d.incidents, [])
        for t in range(162, 166):
            d.update(snap(t, 0.0, field=racing))
        self.assertEqual([(i["number"], i["t"]) for i in d.incidents], [("51", 160.0)])

    def test_several_cars_stopped_in_a_racing_field_are_still_incidents(self):
        d = IncidentDetector()
        pile_up = [(0.0, False)] * 3 + [(190.0, False)] * 8
        for t in range(100, 106):
            d.update(snap(t, 0.0, field=pile_up))
        self.assertEqual(len(d.incidents), 4)

    def test_cars_in_the_pit_lane_or_garage_never_count_however_many(self):
        # A practice session: most of the field sitting in the garage, some crawling down the pit lane.
        d = IncidentDetector()
        garage = [(0.0, True)] * 12 + [(40.0, True)] * 3
        for t in range(100, 160):
            d.update(snap(t, 190.0, field=garage))
        self.assertEqual(d.incidents, [])
        # They do not make a slow field either: a car that stops out on the track is still seen.
        for t in range(160, 166):
            d.update(snap(t, 0.0, field=garage))
        self.assertEqual([i["number"] for i in d.incidents], ["51"])

    def test_the_source_saying_no_racing_is_obeyed(self):
        d = IncidentDetector()
        for t in range(100, 130):
            d.update(snap(t, 0.0, no_racing=True))
        self.assertEqual(d.incidents, [])


class EndToEndTests(unittest.TestCase):
    def test_simulated_race_runs_and_logs_every_lap(self):
        with tempfile.TemporaryDirectory() as tmp:
            sim = Simulator(race_minutes=45, seed=11)
            eng = Engineer(log_dir=tmp, tyre_sets=4)
            state = None
            while not sim.finished:
                sim.step(0.5)
                state = eng.update(sim.snapshot())
            p = state["player"]
            self.assertGreater(p["lap"], 20)
            self.assertAlmostEqual(p["fuel_per_lap"], sim.player.burn, delta=0.05)
            self.assertAlmostEqual(p["energy_per_lap"], sim.player.eburn, delta=0.1)
            self.assertAlmostEqual(state["tyres"]["wear_per_lap"][0], sim.player.wear[0], delta=0.03)
            self.assertGreaterEqual(sim.player.pit_stops, 1)
            self.assertGreater(sim.player.fuel, 0.0, "the simulated driver should never run dry")
            tracks = history.overview(tmp)
            self.assertEqual(len(tracks), 1)
            sess = tracks[0]["sessions"][0]
            self.assertEqual(sess["laps"], len(eng.lap_log))
            detail = history.session(tmp, tracks[0]["slug"], sess["file"])
            self.assertEqual(len(detail["laps"]), len(eng.lap_log))
            self.assertIsNone(history.session(tmp, "..", sess["file"]))


def race_with_lock(key, *, minutes, seed, lock_on_lap=5):
    """Run a simulated race in which the driver locks one plan and then obeys the pit banner."""
    sim = Simulator(race_minutes=minutes, seed=seed)
    eng = Engineer(log_dir=None, tyre_sets=4)
    seen = {"locked": None, "guides": [], "low": 100.0, "boxed_on": [], "pitted_on": [], "takes": []}
    was_in_pit = False
    while not sim.finished:
        sim.step(0.5)
        state = eng.update(sim.snapshot())
        sim.follow(eng.orders)
        p, g = state["player"], state["guide"]
        seen["low"] = min(seen["low"], p["energy_pct"], p["fuel_l"])
        if seen["locked"] is None and p["lap"] >= lock_on_lap:
            chosen = next((x for x in state["plans"] if x["key"] == key), None)
            if chosen:
                eng.select_plan(chosen["id"])
                seen["locked"] = chosen
        if g:
            seen["guides"].append(g)
            if g["phase"] == "box" and p["lap"] not in seen["boxed_on"]:
                seen["boxed_on"].append(p["lap"])
            if p["in_pit"] and not was_in_pit:
                seen["pitted_on"].append(p["lap"])
                seen["takes"].append((g["take"], p["fuel_l"]))
        was_in_pit = p["in_pit"]
    seen.update(sim=sim, eng=eng, state=state)
    return seen


class LockedPlanTests(unittest.TestCase):
    base = dict(current_lap=10, lap_frac=0.0, laps_to_finish=30.0, fuel_l=30.0, fuel_per_lap=3.0, capacity_l=90.0)

    def test_follow_plan_keeps_the_committed_lap(self):
        self.assertEqual(follow_plan(stop_lap=15, **self.base)["stops"][0]["lap"], 15)
        self.assertEqual(follow_plan(stop_lap=None, **self.base)["stops"][0]["lap"], 18)   # 19 = nothing in hand
        self.assertIsNone(follow_plan(stop_lap=22, **self.base), "30 L cannot reach the end of lap 22")
        self.assertIsNone(follow_plan(stop_lap=9, **self.base), "that lap has gone")

    def test_plans_do_not_flip_on_rounding(self):
        # A fill sized exactly for the last stint must count as enough every time: as the
        # burn rate creeps up the stop count may rise, but it must never flick back down.
        exact = Assumptions(finish_margin_laps=0.0)
        counts = [build_plans(current_lap=5, lap_frac=0.3, laps_to_finish=40.7, fuel_l=60.0, fuel_per_lap=3.17,
                              capacity_l=90.0, energy_pct=70.0, energy_per_lap=7.41 + i * 0.0007,
                              assume=exact)[0]["stop_count"] for i in range(400)]
        self.assertEqual(counts, sorted(counts))

    def test_pit_now_is_called_then_the_rest_runs_long(self):
        r = race_with_lock("now", minutes=60, seed=3)
        lock_lap = r["locked"]["stops"][0]["lap"]
        first = r["guides"][0]
        self.assertEqual((first["phase"], first["headline"], first["stop_lap"]), ("box", "BOX THIS LAP", lock_lap))
        self.assertEqual(r["pitted_on"][0], lock_lap)
        # Every later stop happens on a lap the banner called, and the car never runs dry.
        self.assertEqual(r["pitted_on"], r["boxed_on"])
        self.assertGreater(r["low"], 0.0)
        self.assertIn("Run long", {g["name"] for g in r["guides"]})
        self.assertIn("pit", {g["phase"] for g in r["guides"]})

    def test_countdown_and_fuel_taken_match_the_banner(self):
        r = race_with_lock("long", minutes=60, seed=3)
        stop_lap = r["locked"]["stops"][0]["lap"]
        heads = [g["headline"] for g in r["guides"]]
        self.assertIn("Box next lap", heads)
        self.assertLess(heads.index("Box next lap"), heads.index("BOX THIS LAP"))
        self.assertEqual(r["pitted_on"][0], stop_lap)
        take, fuel_in = r["takes"][0]
        after = next(e for e in r["eng"].lap_log if e["lap"] == stop_lap + 1)
        # Fuel a lap after the stop = fuel at pit entry + what the banner said to add - about a lap's burn.
        self.assertAlmostEqual(after["fuel_l"], fuel_in + take["add_l"] - r["sim"].player.burn, delta=1.0)

    def test_saving_plan_sets_a_burn_target_and_cuts_a_stop(self):
        r = race_with_lock("save", minutes=45, seed=1)
        self.assertIsNotNone(r["locked"], "this race should offer a saving plan")
        self.assertEqual(r["sim"].player.pit_stops, r["locked"]["stop_count"])
        self.assertGreater(r["low"], 0.0)
        target = r["guides"][0]["save"]
        self.assertGreater(target["still_to_find_pct"], 0)
        self.assertLess(r["guides"][-1]["save"]["still_to_find_pct"], 0.3)
        self.assertAlmostEqual(r["state"]["player"]["fuel_per_lap"], target["fuel_target"], delta=0.03)

    def test_unreachable_lap_warns_with_the_latest_safe_lap(self):
        sim = Simulator(race_minutes=60, seed=3)
        eng = Engineer(log_dir=None)
        state = None
        while sim.player.laps < 5:
            sim.step(0.5)
            state = eng.update(sim.snapshot())
        eng.select_plan("A")
        sim.step(0.5)
        good = eng.update(sim.snapshot())["guide"]
        eng._locked["stop_lap"] = good["stop_lap"] + 3          # commit to a lap the car cannot reach
        sim.step(0.5)
        bad = eng.update(sim.snapshot())["guide"]
        self.assertIn("Cannot reach lap", bad["warning"])
        self.assertEqual(bad["stop_lap"], good["stop_lap"])
        eng.select_plan(None)
        sim.step(0.5)
        self.assertIsNone(eng.update(sim.snapshot())["guide"])
        self.assertIsNone(eng.orders)


def other_car(place, laps, frac, *, cls="LMGT3", best=None, car_id=2):
    return CarSnap(id=car_id, number="8", driver="Rival", cls=cls, place=place, laps=laps, lap_frac=frac,
                   x=0.0, y=0.0, speed_kph=200.0, in_pit=False, last_lap_s=best, best_lap_s=best)


class Stint:
    """Drives a made-up car round a made-up track for an Engineer, twenty updates a lap."""

    def __init__(self, eng, *, race_s=3600.0, fuel=90.0, tread=(100.0,) * 4, first_lap=0, place=1,
                 others=(), extra=None, calls=None, left=None):
        self.eng, self.calls, self.said = eng, calls, []
        self.race_s, self.left = race_s, left          # `left`: time left as a function of laps done so far
        self.fuel, self.tread = fuel, list(tread)
        self.laps, self.place, self.others, self.extra = first_lap, place, list(others), dict(extra or {})
        self.et = self.lap_start = 0.0
        self.last = self.best = None
        self.finished = self.in_pit = False
        self.flag, self.yellow = "green", [False] * 3
        self.state = None

    def frame(self, frac, fuel=None, tread=None):
        player = CarSnap(id=1, number="94", driver="You", cls="LMGT3", place=self.place, laps=self.laps,
                         lap_frac=frac, x=0.0, y=0.0, speed_kph=0.0 if self.in_pit else 200.0, in_pit=self.in_pit,
                         last_lap_s=self.last, best_lap_s=self.best, lap_start_s=self.lap_start,
                         last_sectors=None if self.last is None else (self.last * 0.3, self.last * 0.3, self.last * 0.4))
        left = self.left(self.laps + frac) if self.left else max(0.0, self.race_s - self.et)
        snap = Snapshot(
            elapsed_s=self.et, time_left_s=left, flag="finish" if self.finished else self.flag,
            yellow_sectors=list(self.yellow), cars=[player, *self.others], player_id=1,
            fuel_l=self.fuel if fuel is None else fuel, fuel_capacity_l=100.0, energy_pct=None,
            track_name="Test Ring", track_length_m=5000.0, finished=self.finished,
            tyre_tread_pct=list(self.tread if tread is None else tread), extra=dict(self.extra))
        self.state = self.eng.update(snap)
        if self.calls:
            self.said += self.calls.update(self.state)
        return self.state

    def hold(self, seconds, burn=0.0):
        """Stand at the start of the lap (a grid, a formation lap held at zero) for a while."""
        for i in range(1, int(seconds / 5) + 1):
            self.et += 5.0
            self.frame(0.0, fuel=self.fuel - burn * i * 5.0 / seconds)
        self.fuel -= burn
        self.lap_start = self.et

    def part(self, upto, lap_s=100.0, burn=3.0, wear=(1.0,) * 4, hit=None, start=0.0):
        """Drive the current lap from `start` up to (not including) `upto`; `hit` = (where, wheel, % lost)."""
        for step in range(round(start * 20), round(upto * 20)):
            frac = step / 20
            self.et = self.lap_start + frac * lap_s
            tread = [t - w * frac - (hit[2] if hit and i == hit[1] and frac >= hit[0] else 0.0)
                     for i, (t, w) in enumerate(zip(self.tread, wear))]
            self.frame(frac, fuel=self.fuel - burn * frac, tread=tread)
        return self.state

    def lap(self, lap_s=100.0, burn=3.0, wear=(1.0,) * 4, hit=None, start=0.0):
        """Drive the rest of the lap and cross the line; the next update is the first of the new lap."""
        self.part(1.0, lap_s, burn, wear, hit, start)
        self.fuel -= burn
        self.tread = [t - w - (hit[2] if hit and i == hit[1] else 0.0) for i, (t, w) in enumerate(zip(self.tread, wear))]
        self.laps += 1
        self.lap_start += lap_s
        self.et = self.lap_start
        self.last, self.best = lap_s, min(lap_s, self.best or lap_s)
        return self.state

    def line(self):
        """The first update of the new lap, on the line."""
        return self.frame(0.0)


class RepresentativeLapTests(unittest.TestCase):
    """One rule for which laps count, for lap times, fuel, energy and tyres alike."""

    def test_the_opening_lap_of_a_race_sets_no_rates(self):
        s = Stint(Engineer(log_dir=None))
        s.lap(lap_s=138.0, burn=3.5, wear=(1.0, 1.2, 3.6, 7.7))        # formation running, cold tyres, a crash
        during = s.lap(lap_s=112.0, burn=2.8, wear=(0.7, 0.7, 0.5, 0.5))
        self.assertTrue(during["player"]["burn_provisional"])
        self.assertAlmostEqual(during["player"]["fuel_per_lap"], 2.8, delta=0.01)   # from lap 2 so far
        self.assertEqual(during["tyres"]["wear_per_lap"], [None] * 4)
        self.assertIsNone(during["tyres"]["laps_left"])
        after = s.line()
        self.assertFalse(after["player"]["burn_provisional"])
        self.assertEqual(after["player"]["burn_laps"], 1)
        self.assertAlmostEqual(after["player"]["fuel_per_lap"], 2.8, delta=0.005)   # not (3.5 + 2.8) / 2
        self.assertEqual(after["tyres"]["wear_per_lap"], [None] * 4)                # one lap is not a wear rate
        self.assertAlmostEqual(after["player"]["avg_lap_s"], 112.0)
        log = s.eng.lap_log
        self.assertEqual([e["clean"] for e in log], [False, True])
        self.assertAlmostEqual(log[0]["fuel_used_l"], 3.5, places=3)                # measured, just not used
        self.assertEqual(log[1]["sectors_s"], [33.6, 33.6, 44.8])
        s.lap(lap_s=112.0, burn=2.8, wear=(0.7, 0.7, 0.5, 0.5))
        self.assertEqual(s.line()["tyres"]["wear_per_lap"], [0.7, 0.7, 0.5, 0.5])   # two are

    def test_the_first_lap_the_app_sees_sets_no_rates(self):
        s = Stint(Engineer(log_dir=None), first_lap=7)         # the app was started mid-race, as the car crossed the line
        s.lap(burn=4.0)
        s.lap(burn=3.0)
        self.assertAlmostEqual(s.line()["player"]["fuel_per_lap"], 3.0, delta=0.005)
        self.assertEqual([e["clean"] for e in s.eng.lap_log], [False, True])

    def test_one_freak_lap_in_the_race_moves_nothing(self):
        s = Stint(Engineer(log_dir=None))
        s.lap(lap_s=130.0)
        for _ in range(3):
            s.lap(burn=3.0, wear=(1.0, 1.0, 0.5, 0.5))
        s.lap(lap_s=125.0, burn=3.6, wear=(1.0, 1.0, 0.5, 0.5), hit=(0.4, 3, 6.0))   # a spin and a flat spot
        after = s.line()
        self.assertAlmostEqual(after["player"]["fuel_per_lap"], 3.0, delta=0.005)
        self.assertEqual(after["tyres"]["wear_per_lap"][3], 0.5)
        self.assertEqual(after["tyres"]["worst_wheel"], "FL")
        self.assertAlmostEqual(s.eng.lap_log[-1]["tyre_wear"][3], 6.5, places=3)     # the log keeps the truth

    def test_a_spin_on_lap_one_is_not_a_tyre_warning_but_a_failed_tyre_is_called_at_once(self):
        calls = PitCalls()
        s = Stint(Engineer(log_dir=None), calls=calls)
        s.lap(hit=(0.3, 3, 14.0))            # 14% gone a third of the way round: "5 laps of tyre", read as a rate
        s.lap()
        self.assertEqual(s.said, [])
        s.part(0.8, hit=(0.5, 3, 83.5))      # and now it really has gone
        self.assertEqual(s.said, ["The rear right tyre has failed. Box this lap."])

    def test_formation_fuel_does_not_skew_the_first_figure(self):
        s = Stint(Engineer(log_dir=None))
        s.hold(105.0, burn=0.6)              # rolling start: the formation lap, held at zero
        mid = s.part(0.5, burn=3.0)
        self.assertTrue(mid["player"]["burn_provisional"])
        self.assertAlmostEqual(mid["player"]["fuel_per_lap"], 3.0, delta=0.01)
        s.lap(burn=3.0, start=0.5)
        s.line()
        self.assertAlmostEqual(s.eng.lap_log[0]["fuel_used_l"], 3.0, places=3)


class RaceLengthInTheEngineerTests(unittest.TestCase):
    def test_the_quiet_end_of_a_timed_race_from_its_last_three_laps(self):
        # 1050 s at 100 s a lap: the flag at the line at 1100 s, 11 laps, no doubt about it. The
        # player's "race_laps_most" (racelength.most) is the count the quiet end goes by (radio.end_laps).
        from race_engineer.radio import end_laps, end_quiet
        s = Stint(Engineer(log_dir=None), race_s=1050.0)
        for _ in range(7):
            s.lap()
        p = s.part(0.5)["player"]
        self.assertEqual((p["race_laps"], p["race_laps_most"], p["laps_done"]), (11, 11, 7))
        self.assertEqual(end_laps(s.state), 4)
        self.assertFalse(end_quiet(s.state))
        s.lap(start=0.5)
        s.part(0.5)
        self.assertEqual(end_laps(s.state), 3)
        self.assertTrue(end_quiet(s.state))

    def test_the_quiet_end_of_a_timed_race_waits_while_one_more_lap_is_possible(self):
        # 1091 s at 100 s a lap: the clock runs out 9 s before the line at 1100 s. The held count is
        # 11 laps, but with twice the band of doubt a 12th is still possible with 8 done: 3 to go by
        # the held count, not sure, not quiet. A lap later the 12th is out of reach: quiet.
        from race_engineer.radio import end_laps, end_quiet
        s = Stint(Engineer(log_dir=None), race_s=1091.0)
        for _ in range(8):
            s.lap()
        p = s.part(0.5)["player"]
        self.assertEqual((p["race_laps"], p["race_laps_most"], p["laps_done"]), (11, 12, 8))
        self.assertEqual(end_laps(s.state), 4)
        self.assertFalse(end_quiet(s.state))
        s.lap(start=0.5)
        p = s.part(0.5)["player"]
        self.assertEqual((p["race_laps"], p["race_laps_most"], p["laps_done"]), (11, 11, 9))
        self.assertTrue(end_quiet(s.state))

    def test_a_new_lap_is_counted_from_its_first_update(self):
        s = Stint(Engineer(log_dir=None))
        s.lap(lap_s=140.0)
        s.lap(lap_s=100.0)
        first = s.line()["player"]
        self.assertEqual((first["avg_lap_s"], first["avg_lap_from"]), (100.0, "laps"))
        s.lap(lap_s=110.0)
        self.assertEqual(s.line()["player"]["avg_lap_s"], 100.0)      # of two laps, the quicker: see below

    def test_before_a_clean_lap_the_class_best_stands_in_not_the_opening_lap(self):
        rival = other_car(1, 1, 0.5, best=113.0)
        s = Stint(Engineer(log_dir=None), place=2, others=[rival], race_s=2700.0)
        s.lap(lap_s=140.0)
        p = s.part(0.5)["player"]
        self.assertEqual((p["avg_lap_s"], p["avg_lap_from"]), (113.0, "class"))
        # 2510 s left at 113 s a lap: 23 or 24 laps in all. On the 140 s opening lap it read 19.
        self.assertIn(p["race_laps"], (23, 24))
        other_class = Stint(Engineer(log_dir=None), place=2, others=[other_car(1, 1, 0.5, cls="Hypercar", best=95.0)])
        other_class.lap(lap_s=140.0)
        p = other_class.part(0.5)["player"]
        self.assertEqual((p["avg_lap_s"], p["avg_lap_from"]), (140.0, "own"))

    def test_saved_laps_at_this_track_come_before_the_class_best(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "test-ring"
            folder.mkdir()
            rows = [{"type": "session", "track": "Test Ring", "cls": "LMGT3"}]
            rows += [{"lap": i + 1, "lap_time_s": t, "clean": c} for i, (t, c) in
                     enumerate([(150.0, False), (101.0, True), (102.0, True), (103.0, True)])]
            (folder / "20260101-120000.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
            newer = [{"type": "session", "track": "Test Ring", "cls": "Hypercar"}]
            newer += [{"lap": i + 1, "lap_time_s": 90.0, "clean": True} for i in range(5)]
            (folder / "20260201-120000.jsonl").write_text("\n".join(json.dumps(r) for r in newer), encoding="utf-8")
            self.assertAlmostEqual(history.reference_lap(tmp, "test-ring", "LMGT3"), 102.0)
            self.assertAlmostEqual(history.reference_lap(tmp, "test-ring", "Hypercar"), 90.0)
            self.assertIsNone(history.reference_lap(tmp, "test-ring", "LMP2"))
            self.assertIsNone(history.reference_lap(tmp, "test-ring", "LMGT3", min_clean_laps=4))
            self.assertIsNone(history.reference_lap(tmp, "elsewhere", "LMGT3"))
            self.assertIsNone(history.reference_lap(tmp, "..", "LMGT3"))

            s = Stint(Engineer(log_dir=tmp), place=2, others=[other_car(1, 1, 0.5, best=113.0)])
            s.lap(lap_s=140.0)
            p = s.part(0.5)["player"]
            self.assertEqual((p["avg_lap_s"], p["avg_lap_from"]), (102.0, "history"))
            s.lap(lap_s=108.0, start=0.5)
            p = s.line()["player"]
            self.assertEqual((p["avg_lap_s"], p["avg_lap_from"]), (108.0, "laps"))   # the driver's own lap wins

    def test_the_leader_decides_how_long_the_race_is(self):
        # 20 s behind a leader who crosses the line 5 s before time runs out: one more lap for all.
        def state(place, others):
            s = Stint(Engineer(log_dir=None), place=place, others=others, race_s=3600.0)
            for _ in range(3):
                s.lap()
            s.race_s = s.et + 80.0 + 305.0                 # 305 s left when the player is 80% round lap 4
            return s.part(0.85)["player"]
        alone = state(1, [])
        behind = state(2, [other_car(1, 4, 0.0)])          # the leader has just started lap 5
        self.assertEqual((alone["race_laps"], behind["race_laps"]), (7, 8))

    def test_lap_limited_race_counts_laps_not_seconds(self):
        # As the game reader reports it: time left worked out from the leader's laps to go at the
        # best lap (98 s here, against the 100 s actually being driven).
        for limit in (10, 80):
            s = Stint(Engineer(log_dir=None), extra={"max_laps": limit, "clock_left_s": None, "session": 10},
                      left=lambda done, n=limit: (n - done) * 98.0)
            for _ in range(4):
                s.lap()
            p = s.part(0.5)["player"]
            self.assertEqual(p["race_laps"], limit)
            self.assertAlmostEqual(p["laps_to_finish"], limit - 4.45, places=2)


class FinishTests(unittest.TestCase):
    def test_simulated_race_freezes_at_the_flag(self):
        sim, eng = Simulator(race_minutes=12, seed=2), Engineer(log_dir=None)
        while not sim.finished:
            sim.step(0.5)
            state = eng.update(sim.snapshot())
        p, laps = state["player"], sim.player.laps
        self.assertTrue(p["finished"])
        self.assertEqual((p["lap"], p["laps_done"], p["race_laps"], p["laps_to_finish"]), (laps, laps, laps, 0.0))
        self.assertEqual(p["status"], "finished")
        self.assertIn(f"{laps} laps", p["advice"])
        self.assertEqual(state["call"]["headline"], f"Finished: {laps} laps.")
        logged = len(eng.lap_log)
        snap = sim.snapshot()                              # the car is put back in the garage, full
        snap.fuel_l, snap.energy_pct, snap.tyre_tread_pct = snap.fuel_capacity_l, 100.0, [100.0] * 4
        me = next(c for c in snap.cars if c.id == snap.player_id)
        me.in_pit, me.lap_frac, me.laps = True, 0.0, me.laps + 1
        later = eng.update(snap)
        for key in ("lap", "laps_done", "fuel_l", "energy_pct", "laps_left", "laps_to_finish", "fuel_per_lap"):
            self.assertEqual(later["player"][key], p[key], key)
        self.assertEqual(later["tyres"], state["tyres"])
        self.assertEqual(len(eng.lap_log), logged)

    def test_flag_out_before_the_players_own_finish(self):
        # Not the leader: the flag is out (the leader is home) while the player still has half a lap to do.
        leader = other_car(1, 4, 0.5)
        s = Stint(Engineer(log_dir=None), place=2, others=[leader], extra={"player_finished": False, "session": 10},
                  race_s=350.0)
        for _ in range(3):
            s.lap()
        s.part(0.5)
        s.finished, leader.laps, leader.lap_frac = True, 5, 0.02
        flagged = s.part(0.75, start=0.5)
        self.assertTrue(flagged["session"]["finished"])
        self.assertFalse(flagged["player"]["finished"])
        self.assertEqual(flagged["player"]["lap"], 4)
        self.assertAlmostEqual(flagged["player"]["laps_to_finish"], 0.3, places=2)
        self.assertAlmostEqual(flagged["player"]["fuel_l"], 90.0 - 3 * 3.0 - 0.7 * 3.0, places=1)   # still live
        self.assertEqual(flagged["call"]["headline"], "Chequered flag. Finish this lap.")
        self.assertEqual(flagged["plans"], [])
        s.lap(start=0.75)
        home = s.line()
        self.assertTrue(home["player"]["finished"])
        self.assertEqual((home["player"]["lap"], home["player"]["laps_done"]), (4, 4))
        self.assertEqual(home["player"]["fuel_l"], 78.0)
        self.assertEqual([e["lap"] for e in s.eng.lap_log], [1, 2, 3, 4])
        s.in_pit, s.fuel = True, 96.0                      # back in the garage
        self.assertEqual(s.frame(0.0)["player"]["fuel_l"], 78.0)
        s.laps += 1                                        # even if the game were to count a lap more
        self.assertEqual(s.frame(0.0)["player"]["laps_done"], 4)
        self.assertEqual(len(s.eng.lap_log), 4)

    def test_the_game_saying_the_player_is_done_is_enough(self):
        s = Stint(Engineer(log_dir=None), extra={"player_finished": False})
        s.lap()
        s.lap()
        s.finished, s.extra["player_finished"] = True, True
        self.assertTrue(s.part(0.3)["player"]["finished"])


class TyreStopTests(unittest.TestCase):
    def worn(self, tyre_sets):
        """Fuel for the rest of the race, tyres for about half of it."""
        s = Stint(Engineer(log_dir=None, tyre_sets=tyre_sets), race_s=2600.0, fuel=95.0, tread=(52.0, 60.0, 70.0, 70.0))
        for _ in range(3):
            s.lap(burn=2.0, wear=(1.5, 1.0, 0.5, 0.5))
        return s

    def test_fuel_to_the_finish_but_not_tyres_offers_the_stop_and_says_so(self):
        s = self.worn(tyre_sets=2)
        state = s.part(0.5, burn=2.0, wear=(1.5, 1.0, 0.5, 0.5))
        self.assertEqual([(p["id"], p["key"], p["stop_count"], p["tyre_risk"]) for p in state["plans"]],
                         [("A", "long", 0, True), ("B", "tyres", 1, False)])
        stop = state["next_stop"]
        self.assertEqual((stop["phase"], stop["tyre_risk"], stop["plan_id"]), ("done", True, "A"))
        # Locked, plan B counts down to its stop like any other, with new tyres to take.
        s.eng.select_plan("B")
        lap = state["plans"][1]["stops"][0]["lap"]
        guide = s.part(0.6, burn=2.0, wear=(1.5, 1.0, 0.5, 0.5), start=0.5)["guide"]
        self.assertEqual((guide["key"], guide["stop_lap"], guide["take"]["new_tyres"]), ("tyres", lap, True))
        self.assertEqual(guide["headline"], f"Box in {lap - 4} laps")

    def test_locked_run_to_the_finish_still_warns_about_the_tyres(self):
        s = self.worn(tyre_sets=1)                         # the one set is on the car: nothing to change to
        state = s.part(0.5, burn=2.0, wear=(1.5, 1.0, 0.5, 0.5))
        self.assertEqual([(p["key"], p["tyre_risk"]) for p in state["plans"]], [("long", True)])
        s.eng.select_plan("A")
        guide = s.part(0.6, burn=2.0, wear=(1.5, 1.0, 0.5, 0.5), start=0.5)["guide"]
        self.assertEqual((guide["phase"], guide["tyre_risk"]), ("done", True))
        self.assertIn("tyres go past the wear limit", guide["sub"])

    def test_run_to_the_finish_is_not_sold_as_no_stop_needed_when_the_tyres_will_not_last(self):
        for sets in (1, 2):                                # with and without a set to change to
            state = self.worn(tyre_sets=sets).part(0.5, burn=2.0, wear=(1.5, 1.0, 0.5, 0.5))
            self.assertIn("tyres go past the wear limit", state["plans"][0]["idea"])
            self.assertEqual(state["call"]["recommended"], "A")
            self.assertEqual(state["call"]["plans"][0]["reason"],
                             "Lowest estimated time cost, but the tyres go past the wear limit.")
        s = Stint(Engineer(log_dir=None, tyre_sets=2), race_s=2600.0, fuel=95.0)
        for _ in range(3):
            s.lap(burn=2.0)
        fine = s.part(0.5, burn=2.0)
        self.assertEqual(fine["plans"][0]["idea"], "No stop needed on current numbers.")
        self.assertEqual(fine["call"]["plans"][0]["reason"], "Lowest estimated time cost.")


class BadReadingTests(unittest.TestCase):
    """One wrong lap position must not make a lap out of part of one, nor lose the figure on show."""

    def test_the_early_figure_is_kept_over_the_line_until_a_newer_one_is_ready(self):
        t = UsageTracker()
        for step in range(10):
            t.update(0, step / 10, 90.0 - 0.3 * step, False, False)    # an opening lap: no sample from it
        t.update(1, 0.0, 87.0, False)
        self.assertEqual(list(t.samples), [])
        self.assertAlmostEqual(t.per_lap, 3.0, places=6)               # it used to go back to None here
        t.update(1, 0.2, 86.4, False)
        self.assertAlmostEqual(t.per_lap, 3.0, places=6)
        self.assertTrue(t.provisional)

    def test_one_zero_reading_in_mid_lap_does_not_start_the_lap_again(self):
        t = UsageTracker()
        drive_laps(t, [3.0])                                # one whole lap; now on the line of the next
        for step in range(1, 10):
            frac = 0.0 if step == 7 else step / 10          # one bad sighting, 70% of the way round
            t.update(1, frac, 87.0 - 0.3 * step, False)
        t.update(2, 0.0, 84.0, False)
        self.assertEqual([round(x, 6) for x in t.samples], [3.0, 3.0])   # not 0.9 for "a lap" from 70% round
        self.assertAlmostEqual(t.per_lap, 3.0, places=6)

    def test_the_car_seen_over_the_line_before_the_lap_count_goes_up(self):
        t = UsageTracker()
        drive_laps(t, [3.0])
        for step in range(1, 10):
            t.update(1, step / 10, 87.0 - 0.3 * step, False)
        t.update(1, 0.01, 84.0, False)                      # over the line, the count one sighting behind
        t.update(2, 0.02, 83.97, False)
        for step in range(1, 10):
            t.update(2, step / 10, 84.0 - 0.3 * step, False)
        t.update(3, 0.0, 81.0, False)
        self.assertEqual(len(t.samples), 3)                 # the lap before and the lap after both whole
        for used in t.samples:
            self.assertAlmostEqual(used, 3.0, delta=0.05)

    def test_no_early_figure_from_running_that_is_not_racing(self):
        t = UsageTracker()
        for step in range(8):                               # a formation lap that shows as real progress
            t.update(0, step / 10, 90.0 - 0.1 * step, False, False, racing=False)
        self.assertIsNone(t.per_lap)                        # it read 1 L a lap, and 90 laps of fuel
        for step in range(8, 10):
            t.update(0, step / 10, 89.3 - 0.3 * (step - 7), False, False)
        self.assertIsNone(t.per_lap)                        # a fifth of a lap raced: too little to go on
        for step in range(4):
            t.update(1, step / 10, 88.4 - 0.3 * step, False)
        self.assertAlmostEqual(t.per_lap, 3.0, places=6)


class RecommendationTests(unittest.TestCase):
    """Which plan is recommended when the sums alone decide: with nothing locked, the voice follows it."""

    @staticmethod
    def plan(pid, key, first_stop, cost, **more):
        return {"id": pid, "key": key, "name": key, "stops": [{"lap": first_stop}] if first_stop else [],
                "est_time_cost_s": cost, "tyre_risk": False, **more}

    def test_a_tie_goes_to_the_plan_that_stops_latest(self):
        plans = [self.plan("A", "long", 22, 147.9), self.plan("B", "now", 10, 147.6, wait_costs_s=0.3)]
        call = strategist.fallback_call(plans, "")
        self.assertEqual(call["recommended"], "A")          # 0.3 s on a rough estimate is no reason to box
        self.assertEqual([p["reason"] for p in call["plans"]],
                         ["As quick as any on estimate, and it stops latest.", "No slower on estimate, but it stops sooner."])
        no_stop = [self.plan("A", "long", None, 16.2), self.plan("B", "tyres", 24, 12.0)]
        self.assertEqual(strategist.pick(no_stop)["id"], "A")           # no stop at all is the latest of all

    def test_pit_now_is_not_the_call_while_it_would_do_as_well_a_lap_from_now(self):
        plans = [self.plan("A", "long", 13, 370.7), self.plan("B", "now", 8, 352.7, wait_costs_s=0.0)]
        call = strategist.fallback_call(plans, "")
        self.assertEqual(call["recommended"], "A")
        self.assertEqual([p["reason"] for p in call["plans"]],
                         ["Pitting now is quicker on estimate, but no quicker than pitting a lap from now.",
                          "About 18 s quicker on estimate, and it will be next lap too: no hurry."])
        plans[1]["wait_costs_s"] = 18.1                     # the last lap the saving is there for
        self.assertEqual(strategist.pick(plans)["id"], "B")
        plans[1]["wait_costs_s"] = None                     # the car cannot do another lap
        self.assertEqual(strategist.pick(plans)["id"], "B")
        self.assertEqual(strategist.pick(plans[1:])["id"], "B")         # and the only plan is the plan

    def test_a_plan_that_runs_a_set_of_tyres_until_it_fails_is_not_recommended_over_one_that_does_not(self):
        plans = [self.plan("A", "long", 27, 80.5, tyre_risk=True, min_tread_pct=-5.0),
                 self.plan("B", "tyres", 19, 130.5, min_tread_pct=27.0)]
        call = strategist.fallback_call(plans, "")
        self.assertEqual(call["recommended"], "B")
        self.assertEqual([p["reason"] for p in call["plans"]],
                         ["Runs a set of tyres until it fails.", "The quicker plans run a set of tyres until it fails."])
        plans[1].update(min_tread_pct=2.0, tyre_risk=True)  # nothing on offer saves the tyres: the sums decide
        self.assertEqual(strategist.pick(plans)["id"], "A")

    def test_pit_now_says_what_waiting_a_lap_would_cost(self):
        race = dict(current_lap=10, lap_frac=0.0, laps_to_finish=30.0, fuel_l=30.0, fuel_per_lap=3.0, capacity_l=90.0)
        now = next(p for p in build_plans(**race) if p["key"] == "now")
        self.assertLess(now["wait_costs_s"], 5.0)
        cheap = build_plans(**race, yellow=True)
        now = next(p for p in cheap if p["key"] == "now")
        self.assertGreater(now["wait_costs_s"], 30.0)       # the yellow will not wait
        self.assertEqual(strategist.pick(cheap)["key"], "now")

    def test_a_race_that_needs_fuel_stops_and_wears_tyres_fast_is_offered_stops_timed_for_the_tyres(self):
        # 4% a lap: a set lasts 17 laps, the fuel 25. Running long takes the first set to the canvas.
        race = dict(current_lap=3, lap_frac=0.0, laps_to_finish=40.0, fuel_l=75.0, fuel_per_lap=3.0, capacity_l=100.0,
                    tyre_tread=95.0, tyre_rate=4.0, tyre_threshold=25.0, tyre_sets_left=2)
        by = {p["key"]: p for p in build_plans(**race)}
        self.assertTrue(by["long"]["tyre_risk"])
        self.assertLess(by["long"]["min_tread_pct"], 0.0)
        swap = by["tyres"]
        self.assertEqual((swap["name"], swap["tyre_risk"], swap["for_tyres"]), ("Stop for tyres", False, True))
        self.assertEqual([(st["lap"], st["new_tyres"]) for st in swap["stops"]], [(19, True), (37, True)])
        self.assertGreater(swap["min_tread_pct"], 25.0)
        self.assertEqual(strategist.pick(list(by.values()))["key"], "tyres")
        # Locked, it stays timed by the tyres after its first stop; an ordinary plan does not.
        kept = follow_plan(stop_lap=19, fresh_tyres=True, for_tyres=True, **race)
        self.assertEqual([(st["lap"], st["new_tyres"]) for st in kept["stops"]], [(19, True), (37, True)])
        plain = follow_plan(stop_lap=19, fresh_tyres=True, **race)
        self.assertEqual([st["lap"] for st in plain["stops"]], [19])
        self.assertTrue(plain["tyre_risk"])


class TyreTemperatureLogTests(unittest.TestCase):
    def test_the_lap_log_keeps_the_temperature_used_and_which_it_is(self):
        s = Stint(Engineer(log_dir=None))
        s.extra.update(tyre_temps_c=[84.3, 88.9, 72.7, 75.6], tyre_temps_from="inner_carcass", tyre_optimal_c=[92.0] * 4,
                       tyre_surface_c=[68.0, 70.0, 52.0, 54.0])
        s.lap()
        s.lap()
        e = s.eng.lap_log[-1]
        self.assertEqual((e["tyre_temps_c"], e["tyre_temps_from"], e["tyre_optimal_c"]),
                         ([84.3, 88.9, 72.7, 75.6], "inner_carcass", [92.0] * 4))


class NotRacingLapTests(unittest.TestCase):
    def test_laps_under_a_full_course_yellow_set_no_rates(self):
        s = Stint(Engineer(log_dir=None))
        s.lap(lap_s=130.0)
        for _ in range(3):
            s.lap(burn=3.0)
        s.flag, s.yellow, s.extra["full_course_yellow"] = "yellow", [True] * 3, True
        for _ in range(3):                                  # under the full-course yellow: twice the time, 40% of the fuel
            s.lap(lap_s=200.0, burn=1.2, wear=(0.2,) * 4)
        s.flag, s.yellow, s.extra["full_course_yellow"] = "green", [False] * 3, False
        after = s.line()
        p = after["player"]
        self.assertAlmostEqual(p["fuel_per_lap"], 3.0, delta=0.005)      # it read 1.2: fuel for 59 laps with 24 in the car
        self.assertEqual(p["avg_lap_s"], 100.0)
        self.assertEqual(after["tyres"]["wear_per_lap"], [1.0] * 4)
        self.assertEqual([e["clean"] for e in s.eng.lap_log], [False, True, True, True, False, False, False])
        self.assertAlmostEqual(s.eng.lap_log[-1]["fuel_used_l"], 1.2, places=3)    # the log keeps the truth

    def test_a_lap_that_goes_yellow_part_way_round_does_not_count_either(self):
        s = Stint(Engineer(log_dir=None))
        s.lap(lap_s=130.0)
        s.lap(burn=3.0)
        s.part(0.5, burn=2.0)
        s.extra["full_course_yellow"] = True                # as the game reader reports it
        s.lap(lap_s=160.0, burn=2.0, start=0.5)
        s.extra["full_course_yellow"] = False
        p = s.line()["player"]
        self.assertAlmostEqual(p["fuel_per_lap"], 3.0, delta=0.005)
        self.assertEqual([e["clean"] for e in s.eng.lap_log], [False, True, False])

    def test_one_slow_lap_does_not_shorten_the_race(self):
        s = Stint(Engineer(log_dir=None), race_s=3650.0)
        for _ in range(5):
            s.lap()
        self.assertEqual(s.line()["player"]["race_laps"], 37)           # 3150 s left: 32 more at 100 s
        s.lap(lap_s=130.0, start=0.05)                       # a spin; 3020 s left is still 31 more laps
        p = s.line()["player"]
        self.assertEqual(p["avg_lap_s"], 100.0)              # the mean of the five read 106: two laps short
        self.assertEqual(p["race_laps"], 37)
        self.assertEqual(s.part(0.5)["player"]["race_laps"], 37)

    def test_the_lap_count_waits_while_the_car_is_in_the_pits(self):
        s = Stint(Engineer(log_dir=None), race_s=3650.0)
        for _ in range(5):
            s.lap()
        s.part(0.9)
        s.in_pit = True
        s.lap(start=0.9)
        for _ in range(20):                                 # 100 s stood in the pit box
            s.et += 5.0
            self.assertEqual(s.frame(0.02)["player"]["race_laps"], 37)
        s.lap_start += 100.0
        s.in_pit = False
        self.assertEqual(s.part(0.5, start=0.05)["player"]["race_laps"], 36)       # out again: that time is gone


class LocalYellowTests(unittest.TestCase):
    def test_only_a_full_course_yellow_makes_pitting_now_the_call(self):
        calls = PitCalls()
        s = Stint(Engineer(log_dir=None), fuel=60.0, calls=calls)
        for _ in range(4):
            s.lap()
        green = s.part(0.3)
        cost = next(p for p in green["plans"] if p["key"] == "now")["est_time_cost_s"]
        s.flag, s.yellow = "yellow", [False, True, False]   # a car stopped in sector 2: nobody else slows down
        local = s.part(0.5, start=0.3)
        now = next(p for p in local["plans"] if p["key"] == "now")
        self.assertAlmostEqual(now["est_time_cost_s"], cost, delta=1.0)
        self.assertNotEqual(local["call"]["recommended"], now["id"])
        # Nothing said but the yellow itself (yellows.py: news only, never a box call).
        self.assertEqual(s.said, ["Yellow in sector two."])
        # Every sector lit is still only local yellows unless the game says it has slowed the field:
        # Le Mans Ultimate has no full-course yellow, and three lit sectors there once made the stop
        # "cheap" with every car at racing speed (tests/test_lmu_yellows.py).
        s.yellow = [True, True, True]
        lit = s.part(0.6, start=0.5)
        now = next(p for p in lit["plans"] if p["key"] == "now")
        self.assertAlmostEqual(now["est_time_cost_s"], cost, delta=1.0)
        self.assertNotEqual(lit["call"]["recommended"], now["id"])
        self.assertEqual([w for w in s.said if not w.startswith("Yellow in ")], [])
        s.extra["full_course_yellow"] = True                # the whole field slowed, as iRacing's reader reports it
        full = s.part(0.7, start=0.6)
        now = next(p for p in full["plans"] if p["key"] == "now")
        self.assertLess(now["est_time_cost_s"], cost - 15.0)
        self.assertEqual(full["call"]["recommended"], now["id"])
        self.assertIn("yellow", now["idea"])


class LockedEarlyTests(unittest.TestCase):
    """A plan locked before there is a whole lap to go on must not turn into "Box now" at the line."""

    def test_locking_on_the_first_lap_the_app_sees_never_calls_box_now(self):
        calls = PitCalls()
        s = Stint(Engineer(log_dir=None), first_lap=7, fuel=60.0, calls=calls)
        s.last = s.best = 100.0
        s.part(0.5)
        s.eng.select_plan("A")
        s.lap(start=0.5)
        heads = []
        for upto in (0.1, 0.2, 0.3):
            state = s.part(upto, start=upto - 0.1)
            self.assertIsNotNone(state["guide"])
            heads.append(state["guide"]["headline"])
            self.assertIsNotNone(state["player"]["fuel_per_lap"])       # the figure no longer drops out at the line
        self.assertNotIn("BOX NOW", heads)
        self.assertEqual(s.said, [])                        # it said "Box, box. Box now." with 57 L in the tank

    def test_a_moment_with_no_fuel_figure_keeps_the_plan_as_it_was_shown(self):
        s = Stint(Engineer(log_dir=None), fuel=60.0)
        for _ in range(3):
            s.lap()
        s.part(0.3)
        s.eng.select_plan("A")
        shown = s.part(0.4, start=0.3)["guide"]
        orders = dict(s.eng.orders)
        s.eng.fuel = UsageTracker()                         # as if the figure had gone, for whatever reason
        blank = s.frame(0.45)
        self.assertIsNone(blank["player"]["fuel_per_lap"])
        self.assertEqual(blank["guide"], shown)
        self.assertEqual(s.eng.orders, orders)

    def test_a_saving_plan_with_no_stop_says_what_it_needs_not_run_on_what_you_have(self):
        s = Stint(Engineer(log_dir=None), race_s=2700.0, fuel=77.6)
        s.lap(lap_s=108.0, burn=3.0)
        s.lap(burn=2.9)
        state = s.part(0.3, burn=2.9)
        save = next(p for p in state["plans"] if p["key"] == "save")
        self.assertEqual(save["stops"], [])
        self.assertEqual(state["call"]["recommended"], save["id"])
        target = round(2.9 * (1 - save["save_pct"] / 100), 2)
        self.assertEqual(state["next_stop"]["save"], {"fuel_target": target, "still_to_find_pct": save["save_pct"]})
        s.eng.select_plan(save["id"])
        guide = s.part(0.4, burn=2.9, start=0.3)["guide"]
        self.assertEqual((guide["phase"], guide["sub"]), ("done", f"No stop if you use {target:.2f} L a lap or less."))


class RaceOverTests(unittest.TestCase):
    race = {"player_finished": False, "session": 10}

    def test_a_lapped_car_crossing_just_ahead_of_the_winner_still_has_its_lap_to_do(self):
        leader = other_car(1, 5, 0.99)
        s = Stint(Engineer(log_dir=None), place=2, others=[leader], extra=self.race, race_s=390.0)
        for _ in range(4):
            s.lap()
        # The player starts lap 5 a moment before the leader, right behind, takes the flag.
        s.finished, leader.laps, leader.lap_frac = True, 6, 0.0
        flagged = s.line()
        self.assertFalse(flagged["player"]["finished"])     # it was frozen here, a lap short
        self.assertEqual(flagged["call"]["headline"], "Chequered flag. Finish this lap.")
        s.lap(start=0.05)
        home = s.line()
        self.assertTrue(home["player"]["finished"])
        self.assertFalse(home["player"]["stopped_early"])
        self.assertEqual(home["player"]["laps_done"], 5)
        self.assertEqual([e["lap"] for e in s.eng.lap_log], [1, 2, 3, 4, 5])

    def test_for_the_leader_the_crossing_that_brings_the_flag_is_the_finish(self):
        s = Stint(Engineer(log_dir=None), extra=self.race, race_s=390.0)
        for _ in range(4):
            s.lap()
        s.finished = True
        won = s.line()
        self.assertTrue(won["player"]["finished"])
        self.assertEqual((won["player"]["laps_done"], won["call"]["headline"]), (4, "Finished: 4 laps."))

    def test_the_race_is_over_at_the_line_even_if_the_games_flag_is_a_moment_late(self):
        calls = PitCalls()
        s = Stint(Engineer(log_dir=None), extra=self.race, race_s=395.0, calls=calls)
        for _ in range(4):
            s.lap()
        done = s.line()                                     # time ran out 5 s ago and the leader has crossed since
        self.assertFalse(done["session"]["finished"])       # the game has yet to say so
        self.assertTrue(done["player"]["finished"])         # it showed "lap 5, one lap to go" until it did
        self.assertEqual((done["player"]["laps_done"], done["player"]["laps_to_finish"]), (4, 0.0))
        self.assertEqual(done["call"]["headline"], "Finished: 4 laps.")
        self.assertFalse(done["player"]["stopped_early"])
        s.part(0.3)
        self.assertEqual(s.said, [])

    def test_a_clock_that_never_ran_is_not_a_race_that_has_ended(self):
        for extra, race_s in (({"session": 10}, 0.0),       # joined with no time showing: nothing to go on
                              ({"session": 1}, 250.0)):     # practice: time running out ends nothing for the car
            s = Stint(Engineer(log_dir=None), extra=extra, race_s=race_s)
            for _ in range(4):
                s.lap()
            self.assertFalse(s.line()["player"]["finished"], extra)

    def test_in_the_pit_lane_when_the_flag_comes_out_is_not_the_finish(self):
        leader = other_car(1, 4, 0.9)
        s = Stint(Engineer(log_dir=None), place=2, others=[leader], extra=self.race, race_s=350.0)
        for _ in range(3):
            s.lap()
        s.part(0.9)
        s.in_pit, s.finished, leader.laps, leader.lap_frac = True, True, 5, 0.01
        flagged = s.part(0.95, start=0.9)
        self.assertFalse(flagged["player"]["finished"])     # the line is still ahead, at the end of the pit lane
        s.lap(start=0.95)
        home = s.line()["player"]
        self.assertEqual((home["finished"], home["laps_done"], home["stopped_early"]), (True, 4, False))
        self.assertEqual([e["lap"] for e in s.eng.lap_log], [1, 2, 3, 4])

    def test_a_car_that_retires_is_stopped_not_finished(self):
        s = Stint(Engineer(log_dir=None), extra=self.race)
        s.lap()
        s.lap()
        s.part(0.4)
        # As the game reader reports a retirement: this car is done, with 56 minutes still on the clock.
        s.in_pit, s.finished, s.extra["player_finished"] = True, True, True
        out = s.frame(0.4)
        self.assertEqual((out["player"]["finished"], out["player"]["stopped_early"]), (True, True))
        self.assertEqual(out["call"]["headline"], "Stopped: 2 laps.")
        self.assertEqual(out["player"]["advice"], "Stopped after 2 laps. Fuel, energy and tyres are as the car stopped.")


class PitsAndTyresWordingTests(unittest.TestCase):
    def test_standing_in_the_pits_with_no_fuel_to_plan_on_says_so(self):
        s = Stint(Engineer(log_dir=None), fuel=10.0)
        for _ in range(3):
            s.lap()
        out = s.line()                                      # a litre left: not another lap in it
        self.assertEqual(out["plans"], [])
        self.assertNotEqual(out["player"]["advice"], "In the pits.")
        s.in_pit = True
        box = s.frame(0.02)
        self.assertEqual((box["player"]["advice"], box["call"]["headline"]), ("In the pits.", "In the pits."))

    def test_a_lock_up_on_the_first_lap_that_counts_is_not_a_wear_rate(self):
        calls = PitCalls()
        s = Stint(Engineer(log_dir=None, tyre_sets=2), first_lap=14, race_s=1500.0, tread=(45.0,) * 4, calls=calls)
        s.lap(wear=(0.6,) * 4)                              # the first lap the app sees: never counts
        s.lap(wear=(0.6,) * 4, hit=(0.4, 0, 6.0))           # the next one does, and has a flat spot in it
        one = s.line()
        self.assertEqual(one["tyres"]["wear_per_lap"], [None] * 4)      # it read 6.6% a lap: 2 laps of tyre
        self.assertIsNone(one["tyres"]["laps_left"])
        self.assertFalse(any(p["tyre_risk"] for p in one["plans"]))
        s.lap(wear=(0.6,) * 4)
        # The 6% flat spot is a hit (hits.py): that lap never counts, so one ordinary lap is not a rate yet.
        self.assertEqual(s.line()["tyres"]["wear_per_lap"], [None] * 4)
        s.lap(wear=(0.6,) * 4)
        two = s.line()
        self.assertEqual(two["tyres"]["wear_per_lap"], [0.6] * 4)       # two ordinary laps are
        self.assertEqual(s.said, [])

    def test_a_failed_tyre_is_the_headline_whatever_the_plan(self):
        s = Stint(Engineer(log_dir=None), race_s=1500.0)
        s.lap()
        s.lap()
        fine = s.part(0.3)
        self.assertEqual(fine["call"]["headline"], "Plan A: Run to the finish.")
        s.tread[2] = 0.4
        gone = s.part(0.6, wear=(0.0,) * 4, start=0.3)
        self.assertEqual(gone["call"]["headline"], "Box this lap: the rear left tyre has failed.")
        s.tread[3] = 0.3
        both = s.part(0.8, wear=(0.0,) * 4, start=0.6)
        self.assertEqual(both["call"]["headline"], "Box this lap: the rear left and rear right tyres have failed.")


class HeadlineAgreesWithThePitScreenTests(unittest.TestCase):
    """The main page's headline says what the pit screen's big call says (pit.html drawCall order)."""

    def test_a_failed_tyre_beats_box_now_as_on_the_pit_screen(self):
        s = Stint(Engineer(log_dir=None), fuel=10.0)
        for _ in range(3):
            s.lap()
        out = s.line()                                      # a litre left: not another lap in it
        self.assertEqual((out["plans"], out["next_stop"]["phase"], out["next_stop"]["laps_until"]), ([], "box", None))
        self.assertEqual(out["call"]["headline"], "BOX NOW")
        s.tread[0] = 0.4
        gone = s.frame(0.05)                                # the pit screen: "BOX THIS LAP", the front left
        self.assertEqual(gone["call"]["headline"], "Box this lap: the front left tyre has failed.")

    def test_box_now_from_a_locked_plan_is_the_headline_with_plans_on_offer(self):
        s = Stint(Engineer(log_dir=None), race_s=1500.0)
        s.lap()
        s.lap()
        self.assertTrue(s.part(0.3)["plans"])
        box_now = {"key": "long", "name": "Run long", "phase": "box", "headline": "BOX NOW", "sub": "",
                   "stop_lap": None, "laps_until": None, "take": None, "then": [], "stop_count": 0,
                   "tyre_risk": None, "warning": "Not enough fuel to complete another lap.", "alt": None,
                   "save": None}
        s.eng._guide = lambda *args, **kw: dict(box_now)  # the locked plan says the car cannot do another lap
        out = s.part(0.4, start=0.3)
        self.assertTrue(out["plans"])
        self.assertEqual((out["next_stop"]["phase"], out["next_stop"]["laps_until"]), ("box", None))
        self.assertEqual(out["call"]["headline"], "BOX NOW")     # it read "Plan A: Run to the finish."


class LapCountGoingBackTests(unittest.TestCase):
    def test_one_sighting_of_a_lower_lap_count_logs_no_lap_twice(self):
        s = Stint(Engineer(log_dir=None))
        for _ in range(4):
            s.lap()
        s.part(0.5)
        s.laps -= 1                                         # one bad sighting
        s.frame(0.5)
        s.laps += 1
        s.lap(start=0.55)
        s.lap()
        self.assertEqual([e["lap"] for e in s.eng.lap_log], [1, 2, 3, 4, 5])      # was 1, 2, 3, 4, 3, 4, 5


class MissingOrBadCarDataTests(unittest.TestCase):
    @staticmethod
    def snapshot(cars, t=500.0):
        return Snapshot(elapsed_s=t, time_left_s=3000.0, flag="green", yellow_sectors=[False] * 3, cars=cars,
                        player_id=1, fuel_l=50.0, fuel_capacity_l=100.0, energy_pct=None,
                        track_name="Test Ring", track_length_m=5000.0)

    def test_no_player_car_in_the_snapshot_is_a_wait_not_a_crash(self):
        eng = Engineer(log_dir=None)
        for cars in ([], [other_car(1, 3, 0.2)]):           # nothing yet: a waiting message (it raised StopIteration)
            with self.assertRaises(SourceNotReady) as ctx:
                eng.update(self.snapshot(cars))
            self.assertEqual(str(ctx.exception), "Waiting for your car's data")
        s = Stint(eng, others=[other_car(2, 0, 0.3)])
        s.lap()
        good = s.part(0.5)
        for cars in ([], [other_car(1, 1, 0.4)]):           # after that: the last good state, marked as waiting
            kept = eng.update(self.snapshot(cars, t=s.et + 1.0))
            self.assertEqual(kept["player"], good["player"])
            self.assertEqual(kept["waiting"], "Waiting for your car's data")
        self.assertNotIn("waiting", s.part(0.6, start=0.5))

    def test_a_lap_position_that_is_not_a_number_never_reaches_the_screens(self):
        s = Stint(Engineer(log_dir=None), others=[other_car(2, 0, 0.3)])
        s.lap()
        s.part(0.5)
        s.others = [other_car(2, 1, float("nan"))]
        state = s.frame(float("nan"))
        json.dumps(state, allow_nan=False)                  # raised ValueError: browsers reject NaN
        self.assertEqual([c["frac"] for c in state["cars"]], [0.45, 0.3])   # the last good positions
        self.assertEqual(state["player"]["lap"], 2)


class StopsStateTests(unittest.TestCase):
    """Every car's stops (stopwatch.py) through the Engineer: the state's summary, the stops file, the
    other cars' pit lane samples, and the stops picked up again after an app restart mid-race."""

    def test_every_cars_stops_in_the_state_and_the_file(self):
        from race_engineer import stopwatch
        from race_engineer.simulator import NAMES
        with tempfile.TemporaryDirectory() as logs:
            sim = Simulator(race_minutes=40, seed=3)
            eng = Engineer(log_dir=logs)
            while not sim.finished:
                sim.step(1.0)
                state = eng.update(sim.snapshot())
            stops = state["stops"]
            json.dumps(stops)                                       # sent to the screens as it is
            self.assertIs(stops["fuel_visible"], True)               # the simulator shows every car's fuel
            self.assertTrue(stops["seen"]["slots"]["wear"])
            stopped = [r for r in stops["cars"].values() if r["last"]]
            self.assertGreater(len(stopped), 5)
            for r in stopped:
                self.assertIn(r["last"]["kind"], ("service", "drive-through", "penalty", "garage"))
                self.assertEqual(r["last"]["tyres_how"], "seen")     # the wear is in every car's slot
            mine = stops["models"].get(sim.player.cls)
            self.assertIsNotNone(mine)                               # every class's pit figures, every update
            self.assertEqual(set(stops["models"]), {"Hypercar", "LMP2", "LMGT3"})
            self.assertIn(mine["from"], ("game", "assumed"))
            self.assertTrue(all("age_known" in r and "model" in r for r in stops["cars"].values()))
            files = list(Path(logs).glob("*/*-stops.jsonl"))
            self.assertEqual(len(files), 1)
            text = files[0].read_text(encoding="utf-8")
            rows = [json.loads(x) for x in text.splitlines()]
            self.assertEqual(rows[0]["type"], "stops")
            self.assertEqual(rows[0]["game"], "sim")
            self.assertGreater(len([r for r in rows if r["type"] == "stop"]), 5)
            for name in NAMES + ["You"]:
                self.assertNotIn(name, text)
            # The lap readers never take it for a lap log.
            self.assertFalse(history._SAFE_FILE.match(files[0].name))
            self.assertTrue(stopwatch.STOPS_FILE.match(files[0].name))
            # The other cars' pit lane samples, tagged offline AI (kept for the learning to come).
            got = [x for cls in ("Hypercar", "LMP2", "LMGT3") for x in eng.lanes.field_samples(cls, "field")]
            self.assertTrue(got)
            self.assertEqual({src for _, src in got}, {"ai"})

    def test_resumed_after_an_app_restart_mid_race(self):
        import time as _time
        with tempfile.TemporaryDirectory() as logs:
            sim = Simulator(race_minutes=40, seed=3)
            base = _time.time() - 5000.0                         # the wall clock, following the race's clock
            first = Engineer(log_dir=logs)
            first.stopwatch._wall = lambda: base + sim.t
            while sim.player.laps < 16:
                sim.step(1.0)
                first.update(sim.snapshot())
            for _ in range(10):                                  # every verdict final
                sim.step(1.0)
                first.update(sim.snapshot())
            done = {cid: list(st.stops) for cid, st in first.stints.cars.items() if st.stops and cid != sim.player.id}
            self.assertTrue(done)
            # The app restarts: a new Engineer, the same race going on.
            again = Engineer(log_dir=logs)
            again.stopwatch._wall = lambda: base + sim.t
            sim.step(1.0)
            state = again.update(sim.snapshot())
            self.assertTrue(again.stopwatch.resumed_from)
            self.assertTrue(state["stops"]["resumed"])
            for cid, laps in done.items():
                self.assertEqual(again.stints.cars[cid].stops, laps, cid)
                self.assertEqual(again.stopwatch.cars[cid].n, first.stopwatch.cars[cid].n)
            # The race paused for ten minutes before the restart (the session clock stopped, the wall
            # clock did not): its start now works out ten minutes later; the field fits the file.
            paused = Engineer(log_dir=logs)
            paused.stopwatch._wall = lambda: base + 600.0 + sim.t
            paused.update(sim.snapshot())
            self.assertTrue(paused.stopwatch.resumed_from)
            # A race of its own (a session that started 20 minutes before this file's: a pause only ever
            # moves it later), the file written just now (well within 12 hours): a new file.
            fresh = Engineer(log_dir=logs)
            fresh.stopwatch._wall = lambda: base - 1200.0 + sim.t
            fresh.update(sim.snapshot())
            self.assertIsNone(fresh.stopwatch.resumed_from)


class LapsWordsTests(unittest.TestCase):
    def test_one_lap_is_a_lap_not_laps(self):
        self.assertEqual([laps_words(n) for n in (0, 1, 2, 64)], ["0 laps", "1 lap", "2 laps", "64 laps"])


if __name__ == "__main__":
    unittest.main()
