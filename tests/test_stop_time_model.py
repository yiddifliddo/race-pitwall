"""The stop time model of the live plans (plans.py, engineer._pit_times and engineer._plan_pace).

One rule for the time stood still: in iRacing the tyres are changed while the fuel goes in, so a
stop with both stands the longer of the two (plans.Assumptions.tyres_with_fuel, the rule of
stopwatch.PitModel's `concurrent`); in Le Mans Ultimate the tyres go on top, as before.

And the live plans are ranked on what they lose on track as well as in the pits: the tyre fade,
the fuel weight and the cold out-lap, each only once it has been measured (build_plans' `pace`).
With nothing measured the plans are exactly as before.
"""
from __future__ import annotations

import dataclasses
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer import engineer as engmod  # noqa: E402
from race_engineer import plans as plansmod  # noqa: E402
from race_engineer import undercut as uc  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.model import CarSnap  # noqa: E402
from race_engineer.plans import Assumptions, build_plans, fixed_plan, follow_plan, stand_s, stop_cost_s  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.stopwatch import PitModel  # noqa: E402
from race_engineer.team import Crew  # noqa: E402

# 30 laps to go, fuel for 20: one stop at the end of lap 19, new tyres there (the set would go below 45).
RACE = dict(current_lap=1, lap_frac=0.0, laps_to_finish=30, fuel_l=60.0, fuel_per_lap=3.0, capacity_l=100.0,
            tyre_tread=60.0, tyre_rate=1.0)
IRACING = Assumptions(tyres_with_fuel=True)
PACE = {"fade_s_per_lap": 0.05, "tyre_age_laps": 10.0, "fuel_s_per_l": 0.03, "cold_tyre_s": 1.2}


def plan(plans, key):
    return next(p for p in plans if p["key"] == key)


def fill_s(stop, a=Assumptions()):
    """The fuel side of a stop without virtual energy, from its litres."""
    return a.stationary_s + stop["add_l"] / a.refuel_l_per_s if stop["add_l"] > 0 else 0.0


class StandRuleTests(unittest.TestCase):
    def test_le_mans_ultimate_puts_the_tyres_on_top_as_before(self):
        long_ = plan(build_plans(**RACE), "long")
        st = long_["stops"][0]
        self.assertEqual((st["lap"], st["new_tyres"], st["add_l"]), (19, True, 34.5))
        self.assertEqual(st["est_stop_s"], round(32.0 + fill_s(st) + 18.0))              # 74
        self.assertFalse(Assumptions().tyres_with_fuel)

    def test_iracing_stands_the_longer_of_the_fuel_and_the_tyres(self):
        lmu = plan(build_plans(**RACE), "long")
        ir = plan(build_plans(**RACE, assume=IRACING), "long")
        st = ir["stops"][0]
        self.assertEqual([(s["lap"], s["new_tyres"], s["add_l"]) for s in ir["stops"]],
                         [(s["lap"], s["new_tyres"], s["add_l"]) for s in lmu["stops"]])
        self.assertGreater(fill_s(st), 18.0)                     # the fuel is the longer: the tyres are hidden
        self.assertEqual(st["est_stop_s"], round(32.0 + fill_s(st)))                      # 56, not 74
        self.assertAlmostEqual(lmu["est_time_cost_s"] - ir["est_time_cost_s"], 18.0, delta=0.11)

    def test_iracing_a_short_fill_with_tyres_stands_the_tyre_change(self):
        race = dict(RACE, laps_to_finish=22)
        ir = follow_plan(stop_lap=19, fresh_tyres=True, **race, assume=IRACING)
        lmu = follow_plan(stop_lap=19, fresh_tyres=True, **race)
        st = ir["stops"][0]
        self.assertTrue(st["new_tyres"])
        self.assertLess(fill_s(st), 18.0)
        self.assertEqual(st["est_stop_s"], 32 + 18)
        self.assertEqual(lmu["stops"][0]["est_stop_s"], round(32.0 + fill_s(lmu["stops"][0]) + 18.0))

    def test_a_stop_without_tyres_is_the_same_in_both_games(self):
        race = dict(RACE, tyre_change_pct=None)
        ir, lmu = plan(build_plans(**race, assume=IRACING), "long"), plan(build_plans(**race), "long")
        self.assertFalse(lmu["stops"][0]["new_tyres"])
        self.assertEqual(ir["stops"], lmu["stops"])
        self.assertEqual(ir["est_time_cost_s"], lmu["est_time_cost_s"])

    def test_the_same_rule_as_the_stop_model(self):
        for concurrent in (False, True):
            model = PitModel(base_s=8.0, fuel_tank_s=100.0 / 2.2, tyres4_s=18.0, concurrent=concurrent)
            a = Assumptions(tyres_with_fuel=concurrent)
            for frac in (0.0, 0.1, 0.2, 0.5, 1.0):
                for tyres in (0, 4):
                    self.assertAlmostEqual(stand_s(model.fill_s(frac), model.tyres_s(tyres), a),
                                           model.stand(frac, tyres), places=9, msg=(concurrent, frac, tyres))

    def test_iracing_a_driver_swap_is_hidden_under_the_tyres_too(self):
        # A short stint each (40 minutes at most), so every stop is a swap: in iRacing what a swap adds
        # is only what is longer than the fuel and the tyres together (PitModel: max(fill, swap, tyres)).
        crew = Crew(names=("A", "B"), current=0, driven_s=(0.0, 0.0), block_s=0.0, lap_s=100.0, max_stint_s=2400.0)
        race = dict(RACE, laps_to_finish=40, fuel_l=100.0, crew=crew)
        for a in (Assumptions(), IRACING):
            got = plan(build_plans(**race, assume=a), "long")
            swaps = [s for s in got["stops"] if s["swap_to"]]
            self.assertTrue(swaps, a)
            for s in swaps:
                fill, tyres = fill_s(s, a), (18.0 if s["new_tyres"] else 0.0)
                under = stand_s(fill, tyres, a) if a.tyres_with_fuel else fill
                self.assertAlmostEqual(s["swap_extra_s"], max(under, 20.0) - under, delta=0.06, msg=(a, s))

    def test_iracing_a_swap_at_a_short_fill_with_tyres_adds_only_what_the_tyres_do_not_cover(self):
        # A splash (10.5 L: 12.8 s of fuel) with four tyres (18 s) and a driver swap (20 s): in iRacing the
        # swap adds only the 2 s the tyre change does not cover (32 + 18 + 2 = 52 s); in Le Mans Ultimate
        # the tyres go on top and the swap adds what the fuel does not cover (32 + 12.8 + 18 + 7.2 = 70 s).
        crew = Crew(names=("A", "B"), current=0, driven_s=(0.0, 0.0), block_s=0.0, lap_s=100.0, hold=(19, 1))
        race = dict(RACE, laps_to_finish=22, crew=crew)
        ir = fixed_plan(stop_laps=[19], new_tyres=[True], **race, assume=IRACING)["stops"][0]
        lmu = fixed_plan(stop_laps=[19], new_tyres=[True], **race)["stops"][0]
        for s in (ir, lmu):
            self.assertEqual((s["add_l"], s["new_tyres"], s["swap_to"]), (10.5, True, "B"))
            self.assertLess(fill_s(s), 18.0)
        self.assertEqual((ir["swap_extra_s"], ir["est_stop_s"]), (2.0, 52))
        self.assertEqual(lmu["swap_extra_s"], round(20.0 - fill_s(lmu), 1))
        self.assertEqual(lmu["est_stop_s"], round(32.0 + 18.0 + 20.0))

    def test_the_data_runs_stop_takes_the_same_rule(self):
        race = dict(current_lap=5, lap_frac=0.0, fuel_l=20.0, fuel_per_lap=3.0, energy_per_lap=None, energy_pct=None,
                    capacity_l=100.0, repair_s=0.0)
        stop = {"fill": "full"}
        lmu = Engineer._run_take(stop, 5, dict(race, assume=Assumptions()), menu_ratio=False)
        ir = Engineer._run_take(stop, 5, dict(race, assume=IRACING), menu_ratio=False)
        self.assertEqual(lmu["add_l"], ir["add_l"])
        self.assertEqual(lmu["est_stop_s"], round(32.0 + fill_s(lmu) + 18.0))
        self.assertEqual(ir["est_stop_s"], round(32.0 + max(fill_s(ir), 18.0)))

    def test_the_engineer_sets_the_rule_from_the_game(self):
        for game, want in (("iracing", True), ("lmu", False), (None, False)):
            sim = Simulator(race_minutes=40, seed=1, exact_pits=True)
            eng = Engineer(log_dir=None)
            seen = []

            def spy(**race):
                seen.append(race)
                return plansmod.build_plans(**race)

            with mock.patch.object(engmod, "build_plans", side_effect=spy):
                state = None
                while sim.t < 400.0:
                    sim.step(0.5)
                    snap = sim.snapshot()
                    if game:
                        snap = dataclasses.replace(snap, extra=dict(snap.extra, game=game))
                    state = eng.update(snap)
                    sim.follow(eng.orders)
            self.assertTrue(seen, game)
            self.assertIs(seen[-1]["assume"].tyres_with_fuel, want, game)
            self.assertIs(state["pit_times"]["tyres_with_fuel"], want, game)
            self.assertIs(eng._stop_model(state["player"]["cls"]).concurrent, want, game)
            # The plans of that update, and the same with the other rule: a stop with new tyres stands
            # up to the tyre change less in iRacing; one without, the same.
            race = seen[-1]
            mine = build_plans(**race)
            other = build_plans(**dict(race, assume=dataclasses.replace(race["assume"], tyres_with_fuel=not want)))
            ir, lmu = (mine, other) if want else (other, mine)
            hidden = []
            for p, q in zip(ir, lmu):
                self.assertEqual([s["lap"] for s in p["stops"]], [s["lap"] for s in q["stops"]])
                for s, t in zip(p["stops"], q["stops"]):
                    less = t["est_stop_s"] - s["est_stop_s"]
                    if s["new_tyres"]:
                        hidden.append(less)
                        self.assertTrue(0 <= less <= round(race["assume"].tyre_change_s), (game, s, t))
                    else:
                        self.assertEqual(less, 0, (game, s, t))
            self.assertGreater(max(hidden, default=0), 0, game)
            self.assertIsNone(state["plan_pace"])        # nothing measured this early: the plans as before


class PaceTests(unittest.TestCase):
    def test_nothing_measured_is_the_plans_as_before(self):
        before = build_plans(**RACE)
        for pace in (None, {}, {"fade_s_per_lap": None, "tyre_age_laps": None, "fuel_s_per_l": None, "cold_tyre_s": None},
                     {"fade_s_per_lap": 0.0, "tyre_age_laps": 5.0, "fuel_s_per_l": 0.0, "cold_tyre_s": 0.0},
                     {"fade_s_per_lap": -0.05, "tyre_age_laps": 5.0, "fuel_s_per_l": float("nan"), "cold_tyre_s": True},
                     {"fade_s_per_lap": 0.05},              # a fade with no tyre age to work it from
                     "not a dict"):
            self.assertEqual(build_plans(**RACE, pace=pace), before, pace)
        self.assertTrue(all("pace_cost_s" not in p for p in before))

    def test_the_sums_against_a_car_with_no_tyre_age_and_no_fuel(self):
        # No stop: ten laps on a set 4 laps old, 60 L burning 3 L a lap.
        race = dict(RACE, laps_to_finish=10)
        got = build_plans(**race, pace={"fade_s_per_lap": 0.1, "tyre_age_laps": 4.0, "fuel_s_per_l": 0.03})
        self.assertEqual(len(got), 1)
        p = got[0]
        fade = 0.1 * (4.0 * 10 + 10 * 10 / 2.0)                  # 9.0
        fuel = 0.03 * (60.0 * 10 - 3.0 * 10 * 10 / 2.0)           # 13.5
        self.assertEqual(p["pace_parts_s"], {"fade": round(fade, 1), "fuel_weight": round(fuel, 1), "cold": None})
        self.assertEqual(p["pace_cost_s"], round(fade + fuel, 1))
        self.assertEqual(p["est_time_cost_s"], round(fade + fuel, 1))

    def test_stops_and_stop_times_are_not_changed_only_the_cost(self):
        before, after = build_plans(**RACE), build_plans(**RACE, pace=PACE)
        self.assertEqual([p["key"] for p in after], [p["key"] for p in before])
        for b, p in zip(before, after):
            self.assertEqual(p["stops"], b["stops"])
            self.assertAlmostEqual(stop_cost_s(p), b["est_time_cost_s"], delta=0.11)
            self.assertAlmostEqual(p["est_time_cost_s"], b["est_time_cost_s"] + p["pace_cost_s"], delta=0.11)
            self.assertEqual(set(p["pace_parts_s"]), {"fade", "fuel_weight", "cold"})
        self.assertEqual(stop_cost_s(before[0]), before[0]["est_time_cost_s"])

    def test_a_measured_fade_ranks_fresh_tyres_above_keeping_a_fading_set(self):
        # 55 laps, a tank for 30: one stop. The tread lasts (95%, half a percent a lap) and the 45% rule
        # is off, so running long keeps the set, and plan C fits new ones at the same stop for pace.
        race = dict(current_lap=1, lap_frac=0.0, laps_to_finish=55, fuel_l=90.0, fuel_per_lap=3.0, capacity_l=90.0,
                    tyre_tread=95.0, tyre_rate=0.5, tyre_change_pct=None)
        before = build_plans(**race)
        fresh = plan(before, "tyres")
        self.assertEqual(fresh["name"], "Fresh tyres early")
        self.assertFalse(plan(before, "long")["stops"][0]["new_tyres"])
        self.assertTrue(fresh["stops"][0]["new_tyres"])
        self.assertGreater(fresh["vs_best_s"], 15.0)            # the tyre change only, without the fade
        after = build_plans(**race, pace={"fade_s_per_lap": 0.05, "tyre_age_laps": 10.0})
        fresh, long_ = plan(after, "tyres"), plan(after, "long")
        self.assertEqual(fresh["vs_best_s"], 0.0)               # the fade a kept set loses pays for the change
        self.assertGreater(long_["vs_best_s"], 15.0)
        self.assertGreater(long_["pace_parts_s"]["fade"], fresh["pace_parts_s"]["fade"] + 30.0)

    def test_a_bigger_fill_carries_its_weight(self):
        after = build_plans(**RACE, pace={"fuel_s_per_l": 0.03})
        now, long_ = plan(after, "now"), plan(after, "long")
        # The same litres in either way, but put in now they are carried 18 laps longer.
        self.assertEqual(now["stops"][0]["add_l"], long_["stops"][0]["add_l"])
        carried = 0.03 * now["stops"][0]["add_l"] * (long_["stops"][0]["lap"] - now["stops"][0]["lap"])
        self.assertAlmostEqual(now["pace_parts_s"]["fuel_weight"] - long_["pace_parts_s"]["fuel_weight"], carried,
                               delta=0.11)
        self.assertEqual(now["pace_parts_s"]["fade"], None)
        # What waiting a lap costs holds it too: the same stop a lap later, with the time on track.
        later = follow_plan(stop_lap=2, **RACE, pace={"fuel_s_per_l": 0.03})
        self.assertAlmostEqual(now["wait_costs_s"], later["est_time_cost_s"] - now["est_time_cost_s"], delta=0.11)

    def test_the_cold_out_lap_a_quarter_a_tyre(self):
        cold = {"cold_tyre_s": 2.0}
        long_ = plan(build_plans(**RACE, pace=cold), "long")
        self.assertTrue(long_["stops"][0]["new_tyres"])
        self.assertEqual(long_["pace_parts_s"], {"fade": None, "fuel_weight": None, "cold": 2.0})
        kept = plan(build_plans(**dict(RACE, tyre_change_pct=None), pace=cold), "long")
        self.assertFalse(kept["stops"][0]["new_tyres"])
        self.assertEqual(kept["pace_parts_s"]["cold"], 0.0)
        fronts = fixed_plan(stop_laps=[19], new_tyres=[("FL", "FR")], corner_tread=[60.0, 60.0, 70.0, 70.0],
                            corner_rates=[1.0, 1.0, 0.5, 0.5], **RACE, pace=cold)
        self.assertEqual(fronts["stops"][0]["corners"], ["FL", "FR"])
        self.assertEqual(fronts["pace_parts_s"]["cold"], 1.0)

    def test_some_corners_only_freshen_those_corners(self):
        f, a0 = 0.08, 6.0
        pace = {"fade_s_per_lap": f, "tyre_age_laps": a0}
        tread, rates = [60.0, 60.0, 70.0, 70.0], [1.0, 1.0, 0.5, 0.5]
        fronts = fixed_plan(stop_laps=[19], new_tyres=[("FL", "FR")], corner_tread=tread, corner_rates=rates,
                            **RACE, pace=pace)
        four = fixed_plan(stop_laps=[19], new_tyres=[True], **RACE, pace=pace)
        r1, r2 = 19.0, 11.0
        first = 4 * (a0 * r1 + r1 * r1 / 2.0)
        self.assertAlmostEqual(four["pace_parts_s"]["fade"], f / 4.0 * (first + 4 * (r2 * r2 / 2.0)), delta=0.06)
        self.assertAlmostEqual(fronts["pace_parts_s"]["fade"],
                               f / 4.0 * (first + 2 * (r2 * r2 / 2.0) + 2 * ((a0 + r1) * r2 + r2 * r2 / 2.0)), delta=0.06)

    def test_a_change_of_tyre_kind_leaves_the_fade_and_the_out_lap_out(self):
        change = {"to": "wet", "name": "Wet", "gain_s_per_lap": 0.0, "horizon_laps": None, "sets_left": None,
                  "tyre_rate": None}
        got = build_plans(**RACE, change=change, pace=PACE)
        for p in got:
            self.assertEqual(p["change_to"], "wet")
            self.assertIsNone(p["pace_parts_s"]["fade"])
            self.assertIsNone(p["pace_parts_s"]["cold"])
            self.assertIsNotNone(p["pace_parts_s"]["fuel_weight"])
        # No set of the new kind left: nothing changes kind, so the old kind's figures count again.
        blocked = build_plans(**RACE, change=dict(change, sets_left=0), pace=PACE)
        self.assertTrue(all(p["change_blocked"] and p["pace_parts_s"]["fade"] is not None for p in blocked))

    def test_the_race_day_planner_is_not_changed(self):
        # raceplan.py and raceday.py cost the time on track themselves: fixed_plan without `pace` is as before.
        got = fixed_plan(stop_laps=[19], new_tyres=[True], **RACE)
        self.assertNotIn("pace_cost_s", got)
        self.assertEqual(got["est_time_cost_s"], plan(build_plans(**RACE), "long")["est_time_cost_s"])


def laps(fade, n, age0=1, base=100.0, noise=(0.2, -0.1, 0.15, -0.2, 0.05)):
    """A set's clean laps as the Engineer keeps them: (tyre age, lap time, fuel on board)."""
    return [(age0 + i, base + fade * (age0 + i) + noise[i % len(noise)], 80.0 - 3.0 * i) for i in range(n)]


class PlanPaceTests(unittest.TestCase):
    """engineer._plan_pace: only what was measured goes to the plans."""

    def eng(self, book=None, cold=(), lane="assumed"):
        e = Engineer(log_dir=None)
        e._book_fig = {k: {"v": v, "from": "measured"} for k, v in (book or {}).items()}
        e._cold_samples.extend(cold)
        e._lane_from = lane
        return e

    @staticmethod
    def ctx(mine, fuel_from="assumed", c_fuel=uc.FUEL_S_PER_L, done=9):
        return {"mine": mine, "fade": uc.fit_fade(mine, c_fuel), "fuel_from": fuel_from, "c_fuel": c_fuel,
                "done": done}

    PLAYER = CarSnap(id=0, number="1", driver="You", cls="Hypercar", place=1, laps=9, lap_frac=0.25,
                     x=0.0, y=0.0, speed_kph=200.0, in_pit=False)

    def test_nothing_measured(self):
        self.assertIsNone(self.eng()._plan_pace(self.ctx(laps(0.3, 4)), self.PLAYER))

    def test_the_fade_once_the_set_shows_it_at_the_low_end(self):
        mine = laps(0.3, uc.OFFER_MIN_LAPS)
        got = self.eng()._plan_pace(self.ctx(mine), self.PLAYER)
        raw = uc.fit_fade(mine, 0.0)                            # the fuel effect only assumed: the laps as they are
        low = raw["s_per_lap"] - uc.t90(raw["laps"] - 2) * raw["se"]
        self.assertGreater(low, 0.0)
        self.assertEqual(got, {"fade_s_per_lap": round(low, 4), "fade_from": "laps", "tyre_age_laps": 9.25,
                               "fuel_s_per_l": None, "fuel_from": None, "cold_tyre_s": None, "cold_from": None})
        self.assertLess(got["fade_s_per_lap"], 0.3)

    def test_a_fade_lost_in_the_noise_counts_for_nothing(self):
        mine = laps(0.01, uc.OFFER_MIN_LAPS, noise=(0.6, -0.5, 0.4, -0.7, 0.5))
        self.assertIsNone(self.eng()._plan_pace(self.ctx(mine), self.PLAYER))
        # ... and the car book does not stand in for the set's own laps once they are there.
        self.assertIsNone(self.eng(book={"fade_s_per_lap": 0.05})._plan_pace(self.ctx(mine), self.PLAYER))

    def test_the_car_book_until_the_set_has_its_laps(self):
        got = self.eng(book={"fade_s_per_lap": 0.05, "fuel_s_per_l": 0.025, "cold_tyre_s": 1.4})._plan_pace(
            self.ctx(laps(0.3, 4), fuel_from="book", c_fuel=0.025), self.PLAYER)
        self.assertEqual((got["fade_s_per_lap"], got["fade_from"]), (0.05, "book"))
        self.assertEqual((got["fuel_s_per_l"], got["fuel_from"]), (0.025, "book"))
        self.assertEqual((got["cold_tyre_s"], got["cold_from"]), (1.4, "book"))

    def test_a_measured_fuel_effect_is_taken_off_the_laps(self):
        mine = laps(0.3, uc.OFFER_MIN_LAPS)
        got = self.eng()._plan_pace(self.ctx(mine, fuel_from="laps", c_fuel=0.03), self.PLAYER)
        fit = uc.fit_fade(mine, 0.03)
        self.assertEqual(got["fade_s_per_lap"], round(fit["s_per_lap"] - uc.t90(fit["laps"] - 2) * fit["se"], 4))
        self.assertEqual((got["fuel_s_per_l"], got["fuel_from"]), (0.03, "laps"))

    def test_the_assumed_figures_never(self):
        got = self.eng()._plan_pace(self.ctx(laps(0.3, 3), fuel_from="assumed"), self.PLAYER)
        self.assertIsNone(got)                                  # neither uc.FUEL_S_PER_L nor uc.COLD_TYRE_S

    def test_the_cold_out_lap_measured_unless_the_pit_lane_holds_it(self):
        got = self.eng(cold=(1.0, 2.0, 1.6))._plan_pace(self.ctx(laps(0.3, 3)), self.PLAYER)
        self.assertEqual((got["cold_tyre_s"], got["cold_from"]), (1.6, "laps"))
        for lane in Engineer.LANE_HOLDS_COLD:
            self.assertIsNone(self.eng(cold=(1.6,), book={"cold_tyre_s": 1.4}, lane=lane)._plan_pace(
                self.ctx(laps(0.3, 3)), self.PLAYER), lane)


class LiveRaceTests(unittest.TestCase):
    """The simulator's tyres fade 0.3 s a lap for each lap of age: once the set has the laps to show it,
    the live plans are ranked with it (state["plan_pace"], each plan's pace_cost_s)."""

    @classmethod
    def setUpClass(cls):
        sim = Simulator(race_minutes=40, seed=1, exact_pits=True, tyre_fade_s=0.3)
        eng = Engineer(log_dir=None)
        cls.before = cls.after = None
        while not sim.finished and sim.t < 1500.0:
            sim.step(0.5)
            st = eng.update(sim.snapshot())
            sim.follow(eng.orders)
            if st["plans"] and st["plan_pace"] is None and cls.after is None:
                cls.before = st
            if st["plans"] and st["plan_pace"] and not st["player"]["in_pit"]:
                cls.after = st
                break

    def test_before_the_fade_is_measured_the_plans_are_as_before(self):
        self.assertIsNotNone(self.before)
        self.assertTrue(all("pace_cost_s" not in p for p in self.before["plans"]))

    def test_then_the_plans_carry_the_fade(self):
        st = self.after
        self.assertIsNotNone(st)
        pp = st["plan_pace"]
        self.assertEqual(pp["fade_from"], "laps")
        self.assertGreater(pp["fade_s_per_lap"], 0.1)
        self.assertLessEqual(pp["fade_s_per_lap"], 0.35)
        self.assertIsNone(pp["fuel_s_per_l"])                   # the fuel effect is only assumed: left out
        for p in st["plans"]:
            self.assertGreater(p["pace_parts_s"]["fade"], 0.0)
            self.assertAlmostEqual(p["est_time_cost_s"] - p["pace_cost_s"], stop_cost_s(p), delta=1e-9)
        self.assertTrue(math.isclose(min(p["vs_best_s"] for p in st["plans"]), 0.0))


if __name__ == "__main__":
    unittest.main()
