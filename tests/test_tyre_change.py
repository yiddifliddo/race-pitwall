"""Worn tyres (plans.py TYRE_CHANGE_PCT, radio.py change_words): a stop takes new tyres when, kept,
they would go below 45 percent before the next stop or the finish, with five laps or more after it;
the radio says so when a tyre goes below 45."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_radio as rt  # noqa: E402

from race_engineer.plans import TYRE_CHANGE_PCT, build_plans  # noqa: E402
from race_engineer.radio import Radio, change_words, tread_figure, wear_words  # noqa: E402

# 30 laps to go, fuel for 20: one stop. The worst tyre at 60 percent, wearing 1 a lap.
RACE = dict(current_lap=1, lap_frac=0.0, laps_to_finish=30, fuel_l=60.0, fuel_per_lap=3.0, capacity_l=100.0,
            tyre_tread=60.0, tyre_rate=1.0)


def plan(plans, key):
    return next(p for p in plans if p["key"] == key)


class PlanTests(unittest.TestCase):
    def test_a_stop_takes_tyres_that_would_go_below_45(self):
        self.assertEqual(TYRE_CHANGE_PCT, 45.0)
        long_ = plan(build_plans(**RACE), "long")
        # Kept, the set would end the race at 30 (above the 25 wear limit): new ones at the stop.
        self.assertEqual([(s["lap"], s["new_tyres"]) for s in long_["stops"]], [(19, True)])
        self.assertEqual(long_["end_tread_pct"], 89.0)
        old = plan(build_plans(**RACE, tyre_change_pct=None), "long")
        self.assertEqual([(s["lap"], s["new_tyres"]) for s in old["stops"]], [(19, False)])
        self.assertEqual(long_["stops"][0]["est_stop_s"] - old["stops"][0]["est_stop_s"], 18)   # the change

    def test_no_dodging_the_change_by_stopping_early(self):
        # Pitting now at 60 still leaves the set going below 45 before the finish: it is changed
        # too, so stopping early is no cheaper for it.
        plans = build_plans(**RACE)
        self.assertTrue(plan(plans, "now")["stops"][0]["new_tyres"])
        self.assertEqual(plan(plans, "now")["est_time_cost_s"], plan(plans, "long")["est_time_cost_s"])

    def test_a_splash_near_the_end_keeps_them(self):
        long_ = plan(build_plans(**dict(RACE, laps_to_finish=22)), "long")
        self.assertEqual([(s["lap"], s["new_tyres"]) for s in long_["stops"]], [(19, False)])   # 3 laps after
        self.assertEqual(long_["end_tread_pct"], 38.0)

    def test_a_set_that_stays_above_45_is_kept(self):
        long_ = plan(build_plans(**dict(RACE, tyre_tread=90.0)), "long")
        self.assertEqual([s["new_tyres"] for s in long_["stops"]], [False])        # 90 - 30 = 60 at the end

    def test_a_scarce_set_is_kept_for_the_wear_limit(self):
        # One set, 118 laps of 30-lap stints: spent at lap 30 for 45 percent, the race would run past
        # 25 later. So it waits for lap 60, as without the rule.
        race = dict(current_lap=1, lap_frac=0.0, laps_to_finish=118, fuel_l=100, fuel_per_lap=1.5, capacity_l=100,
                    energy_pct=100, energy_per_lap=100 / 30.6, tyre_tread=100, tyre_rate=1.0, tyre_sets_left=1)
        long_ = plan(build_plans(**race), "long")
        self.assertEqual([(s["lap"], s["new_tyres"]) for s in long_["stops"]], [(30, False), (60, True), (90, False)])
        self.assertFalse(long_["tyre_risk"])

    def test_the_next_stop_not_the_finish(self):
        # A fuel-only car (29-lap stints): at the lap-58 stop the tyres are at 76.8 and reach 53.6 by
        # the next stop, so they stay; at lap 87 they would go below 45 before the finish.
        long_ = plan(build_plans(current_lap=1, lap_frac=0.0, laps_to_finish=100, fuel_l=60, fuel_per_lap=2,
                                 capacity_l=60, tyre_tread=100, tyre_rate=0.8), "long")
        self.assertEqual([(s["lap"], s["new_tyres"]) for s in long_["stops"]], [(29, True), (58, False), (87, True)])

    def test_no_set_left_keeps_the_risk(self):
        long_ = plan(build_plans(current_lap=1, lap_frac=0.0, laps_to_finish=70, fuel_l=30, fuel_per_lap=3,
                                 capacity_l=150, tyre_tread=30, tyre_rate=1, tyre_sets_left=1), "long")
        self.assertEqual(long_["min_tread_pct"], 21.0)
        self.assertTrue(long_["tyre_risk"])                      # below 25 before the first stop

    def test_the_wheel_that_goes_below_45_first(self):
        # The rear left (75, 1.0 a lap) reaches the 25 limit first and ends at 46; the front left (46,
        # 0.1 a lap) goes below 45 before the finish: the stop changes them.
        race = dict(RACE, laps_to_finish=30, tyre_tread=75, tyre_rate=1.0)
        self.assertEqual([s["new_tyres"] for s in plan(build_plans(**race), "long")["stops"]], [False])
        both = plan(build_plans(**race, tyre_change_tread=46, tyre_change_rate=0.1), "long")
        self.assertEqual([s["new_tyres"] for s in both["stops"]], [True])

    def test_a_new_set_wears_at_the_faster_rate(self):
        # Fronts just changed (1.0 a lap), rears at 50 (0.3 a lap): after the lap-29 change the new
        # set goes below 45 at the faster rate, so lap 58 changes them too.
        long_ = plan(build_plans(current_lap=1, lap_frac=0.0, laps_to_finish=100, fuel_l=60, fuel_per_lap=2,
                                 capacity_l=60, tyre_tread=100, tyre_rate=1.0, tyre_change_tread=50,
                                 tyre_change_rate=0.3), "long")
        self.assertEqual([(s["lap"], s["new_tyres"]) for s in long_["stops"]], [(29, True), (58, True), (87, False)])

    def test_never_past_the_limit_for_the_rule(self):
        # 3 sets and 24-lap stints: the rule would spend one at the start and leave the end past 25.
        race = dict(current_lap=1, lap_frac=0.0, laps_to_finish=100, fuel_l=60, fuel_per_lap=2, capacity_l=60,
                    energy_pct=100, energy_per_lap=4, tyre_tread=85, tyre_rate=1.7, tyre_sets_left=3)
        for key in ("long", "now"):
            with_rule = plan(build_plans(**race), key)
            self.assertFalse(with_rule["tyre_risk"], key)
            self.assertNotIn("_worn", with_rule)

    def test_a_drivers_stint_ends_the_look_ahead(self):
        from race_engineer.team import Crew
        crew = Crew(names=("A", "B"), current=0, driven_s=(0, 0), block_s=0, lap_s=100, max_stint_s=1500)
        long_ = plan(build_plans(current_lap=1, lap_frac=0.0, laps_to_finish=45, fuel_l=60, fuel_per_lap=2,
                                 capacity_l=60, tyre_tread=70, tyre_rate=1.0, crew=crew), "long")
        # At lap 12 the tyres are at 58 and the next stop (the driver's stint) is at 23, at 47: kept.
        self.assertEqual([(s["lap"], s["new_tyres"]) for s in long_["stops"]], [(12, False), (23, True), (34, False)])

    def test_no_set_left(self):
        long_ = plan(build_plans(**dict(RACE, tyre_sets_left=0)), "long")
        self.assertEqual([s["new_tyres"] for s in long_["stops"]], [False])


def ns(**kw):
    return {"next_stop": kw}


class RadioTests(unittest.TestCase):
    def test_the_advice(self):
        self.assertEqual(change_words(ns(phase="run", take={"lap": 31, "new_tyres": True})),
                         "New tyres at the stop on lap 31.")
        self.assertEqual(change_words(ns(phase="run", take={"lap": 31, "new_tyres": False})),
                         "The stop on lap 31 keeps these tyres.")
        self.assertEqual(change_words(dict(ns(phase="run", take={"lap": 31, "new_tyres": False}),
                                           tyres={"sets_left": 0})), "No new set left for the stop on lap 31.")
        self.assertEqual(change_words(ns(phase="run", take={"lap": 31, "new_tyres": None})),
                         "Plan new tyres for the stop on lap 31.")                    # no wear rate yet
        # No stop: where the tyre below 45 ends, at its own wear.
        done = {"next_stop": {"phase": "done", "tyre_risk": False}, "player": {"laps_to_finish": 10},
                "tyres": {"wear_per_lap": [0.3, 0.5, 1.0, 0.5]}}
        self.assertEqual(change_words(done, 2, [80, 80, 44.6, 80]),
                         "No stop planned: they should last to the finish, at about 35 percent left.")
        self.assertEqual(change_words(done), "No stop planned: they should last to the finish.")
        self.assertEqual(change_words(ns(phase="done", tyre_risk=True)),
                         "They will not last to the finish: plan a stop for tyres.")
        self.assertEqual(change_words(ns(phase="done", tyre_risk=None)), "No stop planned.")
        self.assertEqual(change_words({}), "Change them at the next stop.")
        self.assertEqual(change_words(None), "Change them at the next stop.")

    def test_said_when_a_tyre_goes_below_45(self):
        r = Radio()
        r._wear([62, 62, 46, 62], 0, 1)
        r._held, r._wear_said = [], r._wear_said | r._wear_pending
        stop = ns(phase="run", take={"lap": 31, "new_tyres": True})
        r._wear([61, 61, 44.6, 61], 100, 2, state=stop)
        self.assertEqual([h[0] for h in r._held], [
            "Rear left tread down to 44 percent. Front left 61, front right 61, rear right 61. "
            "New tyres at the stop on lap 31."])
        r._held, r._wear_said = [], r._wear_said | r._wear_pending
        r._wear([60, 60, 43.5, 60], 200, 3, state=stop)
        self.assertEqual(r._held, [])                                             # once a set
        r._wear([100, 100, 100, 100], 300, 4)                                    # new tyres: again from 80
        r._wear([90, 90, 44.9, 90], 400, 5)                                       # (no plan: the default)
        self.assertTrue(r._held[-1][0].endswith("Change them at the next stop."))

    def test_a_figure_is_never_rounded_up_to_a_step(self):
        self.assertEqual([tread_figure(t) for t in (79.6, 80.0, 69.5, 44.7, 45.2, 81.6)], [79, 80, 69, 44, 45, 82])
        # The front left, already said under 80, at 79.6 in the closing list: 79, not 80.
        r = Radio()
        r._wear([79.9, 85, 85, 85], 0, 1)
        r._held, r._wear_said = [], r._wear_said | r._wear_pending
        r._wear([79.6, 85, 79.8, 85], 100, 2)
        self.assertEqual(r._held[-1][0], "Rear left tread down to 79 percent. Front left 79, front right 85, rear right 85.")
        self.assertEqual(wear_words([69.8, 70.2, 80, 79.5], 0), "Front left tread down to 69 percent. "
                                                                "Front right 70, rear left 80, rear right 79.")

    def test_a_step_at_a_report_line_goes_with_the_report(self):
        r = Radio()
        r._wear([85, 85, 85, 85], 0, 11)
        r._held, r._wear_said = [], r._wear_said | r._wear_pending
        r._hold("Tyre report. Tread: fronts 79 and 85, rears 85 and 85 percent.", 100, 300, "tyre_report")
        r._wear([79, 85, 85, 85], 100, 12)
        self.assertEqual([h[3] for h in r._held], ["tyre_report"])            # no second call with the same figures
        r._held = []
        r._wear_said |= r._report_steps                                         # as when the report is said
        r._wear([78.5, 84.5, 84.5, 84.5], 200, 13)
        self.assertEqual(r._held, [])
        # Below 45 at a report line: the call is still made, for what it says about the stop.
        r._hold("Tyre report.", 300, 300, "tyre_report")
        r._wear([44.5, 50, 50, 50], 300, 14, state=ns(phase="run", take={"lap": 20, "new_tyres": True}))
        self.assertEqual([h[3] for h in r._held], ["tyre_report", "wear"])


    def test_through_the_radio(self):
        # A lap at a time: the line under 45 on lap 14 says the plan's stop; lap 12's step goes with
        # the 12-lap report, and nothing is said twice.
        r, log, heard, t = Radio(), [], [], 100.0
        st = dict(rt.state(t), next_stop={"phase": "run", "take": {"lap": 20, "new_tyres": True}})
        r.update(rt.snap(t, [rt.car(1, 0.1)]), st, log)
        treads = {10: [52, 60, 60, 60], 11: [51, 59.5, 59.5, 59.5], 12: [49.6, 59, 59, 59],
                  13: [47, 58.5, 58.5, 58.5], 14: [44.2, 58, 58, 58], 15: [43.5, 57.5, 57.5, 57.5]}
        for lap, tread in treads.items():
            log.append({"lap": lap, "lap_time_s": 75.0, "clean": True, "pitted": False, "tread_pct": tread})
            for _ in range(75):
                t += 1
                st = dict(rt.state(t), next_stop={"phase": "run", "take": {"lap": 20, "new_tyres": True}},
                          tyres={"tread_pct": tread})        # the tread as the car has it now
                r.update(rt.snap(t, [rt.car(1, (t % 75) / 75)]), st, log)
                heard += [(lap, c.tag, str(c)) for c in r.calls if c.tag in ("wear", "tyre_report")]
        # (Lap 10: the first line seen; lap 11: three tyres under 60.)
        self.assertEqual([h[:2] for h in heard], [(10, "wear"), (11, "wear"), (12, "tyre_report"), (14, "wear")], heard)
        self.assertEqual(heard[3][2], "Front left tread down to 44 percent. Front right 58, rear left 58, "
                                      "rear right 58. New tyres at the stop on lap 20.")


if __name__ == "__main__":
    unittest.main()
