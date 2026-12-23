"""Damage: the car's condition, what the damage costs a lap, and whether to repair it (damagecost.py).

Le Mans Ultimate's RepairAndRefuel `wearables` read and shown as the game gives them (scale not
known: never a percentage), the cost of the damage measured on the two clean laps after a hit against
the pace before it, Bernie's one call ("Damage costs 0.8 a lap. 20 laps after the stop: repair at the
stop." / "... not worth repairing."), the plans following it, and the repair seconds cleared when the
game's pit estimate drops its damage part.

No game, no server, no sound: the parsers are given made-up answers, the web API a stand-in on a
local port (Windows only, as the other Le Mans Ultimate source tests), and the Engineer made-up
snapshots.
"""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import damagecost  # noqa: E402
from race_engineer import lmu_source as lmu  # noqa: E402
from race_engineer.damagecost import DamageCost, cost_text, cost_words  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.pitcalls import PitCalls, next_stop  # noqa: E402

from test_lostparts import Car  # noqa: E402

WEB = Path(__file__).resolve().parent.parent / "race_engineer" / "web"
WINDOWS = sys.platform == "win32"


def clean_laps(dc, *laps, level=0):
    for t in laps:
        dc.update(level, in_pit=False, lap_done=True, lap_s=t, clean=True)


def hit_lap(dc, level, lap_s=104.0):
    """The dents go up mid-lap, and that lap ends: never a sample (the damage changed in it)."""
    dc.update(level, in_pit=False)
    dc.update(level, in_pit=False, lap_done=True, lap_s=lap_s, clean=True)


class CostTests(unittest.TestCase):
    def hit(self, before=(100.0, 100.2, 99.8), level=3):
        dc = DamageCost()
        clean_laps(dc, *before)
        hit_lap(dc, level)
        return dc

    def test_two_clean_laps_after_the_hit_against_the_pace_before_it(self):
        dc = self.hit()
        st = dc.state()
        self.assertEqual((st["status"], st["before_s"], st["laps"], st["of"], st["cost_s"]),
                         ("measuring", 100.0, 0, 2, None))
        self.assertEqual(dc.state()["laps"], 0)                              # the lap of the hit: not one
        clean_laps(dc, 100.7, level=3)
        self.assertEqual((dc.state()["status"], dc.state()["laps"]), ("measuring", 1))
        clean_laps(dc, 100.9, level=3)
        st = dc.state()
        self.assertEqual((st["status"], st["laps"]), ("measured", 2))
        self.assertAlmostEqual(st["cost_s"], 0.8)                            # median 100.8 less 100.0
        self.assertIsNone(st["advice"])

    def test_the_pace_before_is_the_median_of_the_last_five_clean_laps(self):
        dc = self.hit(before=(120.0, 101.0, 100.0, 100.0, 99.0, 100.5, 100.0))
        self.assertEqual(dc.state()["before_s"], 100.0)                      # 120 is gone: five kept
        self.assertEqual(damagecost.BEFORE_LAPS, 5)

    def test_laps_that_are_not_clean_or_not_at_pace_are_no_samples(self):
        dc = self.hit()
        dc.update(3, in_pit=False, lap_done=True, lap_s=100.8, clean=False)  # a messy lap
        dc.update(3, in_pit=False, lap_done=True, lap_s=None, clean=True)    # no time
        dc.update(3, in_pit=False, lap_done=True, lap_s=130.0, clean=True)   # 30% slower: no lap at pace
        self.assertEqual(dc.state()["laps"], 0)

    def test_a_negative_cost_is_none(self):
        dc = self.hit()
        clean_laps(dc, 99.5, 99.7, level=3)
        self.assertEqual(dc.state()["cost_s"], 0.0)

    def test_a_new_dent_starts_the_samples_again_against_the_same_pace(self):
        dc = self.hit()
        clean_laps(dc, 100.8, level=3)
        dc.update(5, in_pit=False)                                          # more damage
        st = dc.state()
        self.assertEqual((st["n"], st["status"], st["laps"], st["before_s"]), (2, "measuring", 0, 100.0))
        dc.update(5, in_pit=False, lap_done=True, lap_s=101.5, clean=True)  # the lap it changed in: not one
        clean_laps(dc, 101.4, 101.6, level=5)
        self.assertAlmostEqual(dc.state()["cost_s"], 1.5)

    def test_a_measured_cost_and_its_advice_start_again_with_new_damage(self):
        dc = self.hit()
        clean_laps(dc, 100.8, 100.8, level=3)
        self.assertIsNotNone(dc.advise(33.0, 20, 25))
        dc.update(4, in_pit=False)
        self.assertIsNone(dc.advice)
        self.assertEqual(dc.state()["n"], 2)

    def test_the_repair_ends_it(self):
        dc = self.hit()
        clean_laps(dc, 100.8, 100.8, level=3)
        dc.update(3, in_pit=True)
        dc.update(0, in_pit=True)
        self.assertIsNone(dc.state())
        self.assertIsNone(dc.advice)

    def test_no_pace_before_it_and_damage_already_on_the_car(self):
        dc = DamageCost()
        clean_laps(dc, 100.0)                                                # one lap is not enough
        dc.update(2, in_pit=False)
        self.assertEqual(dc.state()["status"], "no_pace")
        clean_laps(dc, 100.5, 100.5, level=2)
        self.assertEqual(dc.state()["status"], "no_pace")                    # never measured
        late = DamageCost()
        late.update(4, in_pit=False)                                         # joined with dents on the car
        self.assertIsNone(late.state())
        clean_laps(late, 100.0, 100.0, level=4)
        late.update(6, in_pit=False)
        self.assertEqual(late.state()["status"], "no_pace")                  # no undamaged laps to go by

    def test_a_stop_while_measuring_ends_it_and_a_stop_starts_the_pace_again(self):
        dc = self.hit()
        clean_laps(dc, 100.8, level=3)
        dc.update(3, in_pit=True)                                            # stopped, not repaired
        self.assertEqual(dc.state()["status"], "pitted")
        clean_laps(dc, 99.0, 99.0, level=3)
        self.assertEqual(dc.state()["status"], "pitted")
        dc.update(5, in_pit=False)                                           # more damage after the stop
        self.assertEqual(dc.state()["status"], "no_pace")
        fresh = DamageCost()
        clean_laps(fresh, 100.0, 100.0)
        fresh.update(0, in_pit=True)                                         # a stop: these laps go
        fresh.update(0, in_pit=False)
        clean_laps(fresh, 98.0)
        fresh.update(2, in_pit=False)
        self.assertEqual(fresh.state()["status"], "no_pace")                 # one lap on these tyres

    def test_nothing_given_is_nothing(self):
        dc = DamageCost()
        for level in (None, "x", True, float("nan"), -1):
            dc.update(level, in_pit=False, lap_done=True, lap_s=100.0, clean=True)
        self.assertIsNone(dc.state())


class AdviceTests(unittest.TestCase):
    def measured(self, cost=0.8):
        dc = DamageCost()
        clean_laps(dc, 100.0, 100.0, 100.0)
        hit_lap(dc, 3)
        clean_laps(dc, 100.0 + cost, 100.0 + cost, level=3)
        return dc

    def test_not_worth_repairing(self):
        dc = self.measured(0.8)
        adv = dc.advise(33.0, 20, 25)
        self.assertEqual((adv["repair"], adv["laps_after"], adv["laps_left"], adv["gain_s"], adv["repair_s"]),
                         (False, 20, 25, 16.0, 33.0))
        self.assertEqual(adv["words"], "Damage costs 0.8 a lap. 20 laps after the stop: not worth repairing.")

    def test_repair_at_the_stop(self):
        adv = self.measured(2.0).advise(33.0, 20, 25)
        self.assertTrue(adv["repair"])
        self.assertEqual(adv["words"], "Damage costs 2.0 a lap. 20 laps after the stop: repair at the stop.")

    def test_given_once_and_kept(self):
        dc = self.measured(0.8)
        first = dc.advise(33.0, 20, 25)
        self.assertIs(dc.advise(5.0, 40, 45), first)                          # not asked again
        self.assertEqual(dc.state()["advice"], first)

    def test_not_before_the_cost_nor_with_nothing_to_repair_or_no_laps_after_the_stop(self):
        dc = DamageCost()
        clean_laps(dc, 100.0, 100.0)
        hit_lap(dc, 3)
        self.assertIsNone(dc.advise(33.0, 20, 25))                            # still measuring
        dc = self.measured()
        self.assertIsNone(dc.advise(0.0, 20, 25))
        self.assertIsNone(dc.advise(0.4, 20, 25))
        self.assertIsNone(dc.advise(33.0, 0, 5))
        self.assertIsNotNone(dc.advise(33.0, 20, 25))

    def test_a_stop_since_the_advice_marks_it_made(self):
        dc = self.measured(0.8)
        self.assertIs(dc.advise(33.0, 20, 25)["stop_made"], False)
        dc.update(3, in_pit=True)                                             # stopped, not repaired
        dc.update(3, in_pit=False)
        self.assertIs(dc.state()["advice"]["stop_made"], True)
        self.assertFalse(dc.state()["advice"]["repair"])                      # still followed

    def test_the_words(self):
        self.assertEqual(cost_words(0.8, 20, True), "Damage costs 0.8 a lap. 20 laps after the stop: repair at the stop.")
        self.assertEqual(cost_words(1.25, 1, False), "Damage costs 1.2 a lap. 1 lap after the stop: not worth repairing.")
        self.assertEqual(cost_text(0.0), "under 0.1")
        self.assertEqual(cost_text(0.04), "under 0.1")
        self.assertEqual(cost_text(0.06), "0.1")


class CallTests(unittest.TestCase):
    def state(self, advice=None, n=1, in_pit=False, t=100.0):
        plan = {"id": "A", "key": "long", "name": "Run long", "stop_count": 1, "tyre_risk": False,
                "stops": [{"lap": 20, "add_l": 40.0, "energy_to_pct": None, "new_tyres": False, "est_stop_s": 60}]}
        state = {"session": {"elapsed_s": t, "finished": False, "race": True, "in_car": True},
                 "player": {"id": 1, "lap": 9, "in_pit": in_pit}, "cars": [{"id": 1, "frac": 0.3}],
                 "plans": [plan], "call": {"recommended": "A"}, "guide": None,
                 "tyres": {"laps_left": None, "worst_wheel": None, "sets_used": 1, "failed": [], "punctured": []},
                 "damage": {"level": 3, "repair_s": 33.0, "repair_from": "estimate",
                            "cost": {"n": n, "status": "measured", "cost_s": 0.8, "advice": advice}}}
        state["next_stop"] = next_stop(state)
        return state

    def test_said_once_not_urgent(self):
        adv = {"repair": False, "words": "Damage costs 0.8 a lap. 11 laps after the stop: not worth repairing."}
        calls, said = PitCalls(), []
        for i in range(12):
            said += calls.update(self.state(adv, t=100.0 + i * 0.5))
        self.assertEqual(said, [adv["words"]])
        self.assertFalse(said[0].urgent)

    def test_nothing_before_the_advice_and_again_for_a_new_episode(self):
        calls = PitCalls()
        said = []
        for i in range(8):
            said += calls.update(self.state(None, t=100.0 + i * 0.5))
        self.assertEqual(said, [])
        adv = {"repair": True, "words": "Damage costs 2.0 a lap. 11 laps after the stop: repair at the stop."}
        for i in range(8):
            said += calls.update(self.state(adv, n=2, t=110.0 + i * 0.5))
        self.assertEqual(said, [adv["words"]])

    def test_never_after_the_stop_it_was_about(self):
        # Held in the queue until the car reached the pits: the stop is made, the call is dropped.
        adv = {"repair": False, "stop_made": True,
               "words": "Damage costs 0.8 a lap. 11 laps after the stop: not worth repairing."}
        calls, said = PitCalls(), []
        for i in range(12):
            said += calls.update(self.state(adv, t=100.0 + i * 0.5))
        self.assertEqual(said, [])

    def test_not_in_the_pit_lane(self):
        adv = {"repair": False, "words": "Damage costs 0.8 a lap. 11 laps after the stop: not worth repairing."}
        calls, said = PitCalls(), []
        for i in range(8):
            said += calls.update(self.state(adv, in_pit=True, t=100.0 + i * 0.5))
        self.assertEqual(said, [])


def car_with(extra: dict | None = None, calls: PitCalls | None = None) -> Car:
    """test_lostparts' made-up car, its snapshots with `extra` laid over its own (another game, practice)."""
    from race_engineer.model import CarSnap, Snapshot
    car = Car(Engineer(log_dir=None), calls=calls)

    def frame(frac):
        me = CarSnap(id=1, number="94", driver="You", cls="LMGT3", place=1, laps=car.laps, lap_frac=frac, x=0.0,
                     y=0.0, speed_kph=0.0 if car.in_pit else 200.0, in_pit=car.in_pit, last_lap_s=car.last,
                     best_lap_s=car.last, lap_start_s=car.lap_start)
        snap = Snapshot(elapsed_s=car.et, time_left_s=max(0.0, car.race_s - car.et), flag="green",
                        yellow_sectors=[False] * 3, cars=[me], player_id=1, fuel_l=car.fuel, fuel_capacity_l=100.0,
                        energy_pct=None, track_name="Test Ring", track_length_m=5000.0,
                        tyre_tread_pct=list(car.tread), tyre_compound="Medium",
                        extra={"game": "lmu", "compounds_available": ["Medium", "Wet"], "damage": car.dents,
                               "repair_set": True, **(extra or {})})
        car.state = car.eng.update(snap)
        if car.calls:
            car.said += car.calls.update(car.state)
        return car.state
    car.frame = frame
    return car


def hit_and_drive(car: Car, cost: float, laps: int = 3) -> list[dict]:
    """Four laps of 100 s, three dents a third of the way round the fifth, then `laps` laps `cost` slower."""
    for _ in range(4):
        car.lap()
    car.part(0.3)
    car.dents = 3
    car.part(1.0, start=0.3)
    car.laps, car.lap_start, car.et, car.last = car.laps + 1, car.lap_start + 100.0, car.lap_start + 100.0, 100.0
    return [car.lap(lap_s=100.0 + cost) for _ in range(laps)]


class EngineerTests(unittest.TestCase):
    """An LMGT3 on Mediums, 100 s laps on a 5 km track, an hour's race: three dents on lap 5."""

    def drive(self, cost):
        self.car = Car(Engineer(log_dir=None), calls=PitCalls())
        return hit_and_drive(self.car, cost)

    def test_not_worth_repairing_the_plans_and_the_stop_follow_it(self):
        first, second, st = self.drive(0.8)
        self.assertEqual(first["damage"]["cost"]["status"], "measuring")
        self.assertEqual(second["damage"]["cost"]["laps"], 1)
        cost = st["damage"]["cost"]
        self.assertEqual(cost["status"], "measured")
        self.assertAlmostEqual(cost["cost_s"], 0.8)
        adv = cost["advice"]
        self.assertFalse(adv["repair"])
        self.assertEqual(adv["repair_s"], 33.0)                              # 3 dents x 11 s, assumed
        self.assertEqual(adv["laps_after"], st["player"]["race_laps"] - first["next_stop"]["lap"])
        self.assertEqual(adv["words"], f"Damage costs 0.8 a lap. {adv['laps_after']} laps after the stop: "
                                       "not worth repairing.")
        self.assertEqual(st["damage"]["repair_s"], 33.0)                     # the repair is still what it costs
        # The plans no longer repair at the first stop, and the stop says so.
        self.assertTrue(all(not s.get("repair_s") for p in st["plans"] for s in p["stops"]))
        ns = st["next_stop"]
        self.assertIs(ns["take"]["repair"], False)
        self.assertTrue(ns["setup"]["words"].endswith("No repair."), ns["setup"]["words"])
        self.assertEqual([s for s in self.car.said if s.startswith("Damage costs")], [adv["words"]])
        # More laps: not said again.
        self.car.lap(lap_s=100.8)
        self.car.lap(lap_s=100.8)
        self.assertEqual(len([s for s in self.car.said if s.startswith("Damage costs")]), 1)

    def test_repair_at_the_stop(self):
        *_, st = self.drive(6.0)
        adv = st["damage"]["cost"]["advice"]
        self.assertTrue(adv["repair"])
        self.assertTrue(adv["words"].endswith("after the stop: repair at the stop."), adv["words"])
        firsts = [p["stops"][0] for p in st["plans"] if p["stops"]]
        self.assertTrue(firsts and all(s.get("repair_s") == 33 for s in firsts))
        ns = st["next_stop"]
        self.assertIs(ns["take"]["repair"], True)
        self.assertTrue(ns["setup"]["words"].endswith("Repair the damage."), ns["setup"]["words"])
        self.assertEqual([s for s in self.car.said if s.startswith("Damage costs")], [adv["words"]])

    def test_before_the_cost_is_known_the_plans_repair_as_ever(self):
        first, *_ = self.drive(0.8)
        firsts = [p["stops"][0] for p in first["plans"] if p["stops"]]
        self.assertTrue(firsts and all(s.get("repair_s") == 33 for s in firsts))
        self.assertNotIn("repair", first["next_stop"]["take"])

    def test_outside_a_race_it_is_measured_and_not_advised(self):
        car = car_with({"session": 0}, calls=PitCalls())                    # practice
        *_, st = hit_and_drive(car, 1.0)
        self.assertEqual(st["damage"]["cost"]["status"], "measured")
        self.assertAlmostEqual(st["damage"]["cost"]["cost_s"], 1.0)
        self.assertIsNone(st["damage"]["cost"]["advice"])
        self.assertFalse(any(s.startswith("Damage costs") for s in car.said))

    def test_another_game_is_not_measured(self):
        # iRacing's required repair is made at any stop, whatever: only Le Mans Ultimate is asked.
        for game in ("iracing", "sim"):
            car = car_with({"game": game}, calls=PitCalls())
            *_, st = hit_and_drive(car, 6.0)
            self.assertIsNone(car.eng.damage_cost.state(), game)
            self.assertNotIn("cost", st["damage"] or {}, game)
            self.assertFalse(any(s.startswith("Damage costs") for s in car.said), game)

    def test_the_stop_stands_without_the_repair_once_the_menu_is_set_not_to(self):
        # Advised not to repair, and the pit menu read as "Do Not Repair": the time to stand (and so
        # where the car rejoins) has no repair in it. With the menu set to repair it is counted.
        from race_engineer.plans import Assumptions
        for repair_set, want in ((False, 0.0), (True, 33.0)):
            car = car_with({"repair_set": repair_set}, calls=PitCalls())
            *_, st = hit_and_drive(car, 0.8)
            self.assertFalse(st["damage"]["cost"]["advice"]["repair"], repair_set)
            self.assertEqual(car.eng._stand_repair_s(), want, repair_set)
            self.assertEqual(car.eng._stand_now(None, Assumptions())[1], want, repair_set)
        car = car_with({"repair_set": False}, calls=PitCalls())
        *_, st = hit_and_drive(car, 6.0)                                     # advised to repair: counted
        self.assertEqual(car.eng._stand_repair_s(), 33.0)

    def test_a_new_set_at_a_stop_that_does_not_repair_wears_as_the_car_does_now(self):
        # After a hit that took tread, the new set is planned at the raised wear when the stop that
        # fits it leaves the damage on: the menu set not to repair, or the advice not to repair.
        class Tyres:
            hit_marked = True
            per_lap = [3.0, 3.0, 3.0, 4.5]                                    # since the hit

            @staticmethod
            def pre_hit_rates():
                return [3.0, 3.0, 3.0, 3.0]

        eng = Engineer(log_dir=None)
        eng.tyres = Tyres()
        no = {"repair": False, "words": "x"}
        for dmg, want in (({"level": 3, "repair_set": True}, 3.0),
                          ({"level": 3, "repair_set": False}, 4.5),
                          ({"level": 3, "repair_set": True, "cost": {"advice": no}}, 4.5),
                          ({"level": 3, "repair_set": True, "cost": {"advice": dict(no, repair=True)}}, 3.0),
                          ({"level": 3, "repair_set": True, "major": True, "cost": {"advice": no}}, 3.0)):
            eng._damage = dmg
            self.assertEqual(eng._fresh_rate(), want, dmg)

    def test_the_repair_clears_it(self):
        *_, st = self.drive(6.0)
        car = self.car
        car.part(0.95)
        car.in_pit = True
        car.part(1.0, start=0.95)
        car.laps, car.lap_start, car.et = car.laps + 1, car.lap_start + 100.0, car.lap_start + 100.0
        car.frame(0.0)
        car.dents = 0                                                         # repaired in the box
        car.et += 30.0
        in_box = car.frame(0.02)
        self.assertIsNone(in_box["damage"])
        self.assertIsNone(car.eng.damage_cost.state())

    def test_the_condition_reaches_the_state(self):
        from race_engineer.model import CarSnap, Snapshot
        eng = Engineer(log_dir=None)
        me = CarSnap(id=1, number="94", driver="You", cls="LMGT3", place=1, laps=2, lap_frac=0.5, x=0.0, y=0.0,
                     speed_kph=200.0, in_pit=False, last_lap_s=100.0, best_lap_s=100.0, lap_start_s=0.0)

        def snap(cond):
            return Snapshot(elapsed_s=250.0, time_left_s=3000.0, flag="green", yellow_sectors=[False] * 3, cars=[me],
                            player_id=1, fuel_l=50.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring",
                            track_length_m=5000.0, tyre_tread_pct=[90.0] * 4, tyre_compound="Medium",
                            extra={"game": "lmu", **({} if cond is None else {"condition": cond})})
        got = eng.update(snap({"aero": 0.25, "suspension": [0.0, 0.0, 0.1, 0.0], "brakes": [1, 1, 0.9, 0.9]}))
        self.assertEqual(got["condition"], {"aero": 0.25, "suspension": [0.0, 0.0, 0.1, 0.0],
                                            "brakes": [1.0, 1.0, 0.9, 0.9]})
        self.assertEqual(eng.update(snap({"aero": None, "suspension": None, "brakes": [1, 1, 1, 1]}))["condition"],
                         {"aero": None, "suspension": None, "brakes": [1.0, 1.0, 1.0, 1.0]})
        self.assertIsNone(eng.update(snap(None))["condition"])
        self.assertIsNone(eng.update(snap({"aero": "x", "brakes": [1, None, 1, 1]}))["condition"])


class ParserTests(unittest.TestCase):
    def test_the_wearables(self):
        screen = {"wearables": {"body": {"aero": 0.5}, "brakes": [0.1, 0.2, 0.3, 0.4],
                                "suspension": {"FL": 0, "FR": 0, "RL": 0.25, "RR": 0}},
                  "pitStopTimes": {"times": {}}}
        self.assertEqual(lmu.parse_wearables(screen), {"aero": 0.5, "suspension": [0.0, 0.0, 0.25, 0.0],
                                                       "brakes": [0.1, 0.2, 0.3, 0.4]})

    def test_a_part_the_game_does_not_give_is_none(self):
        self.assertEqual(lmu.parse_wearables({"wearables": {"brakes": [1, 1, 1, 1]}}),
                         {"aero": None, "suspension": None, "brakes": [1.0, 1.0, 1.0, 1.0]})
        # Malformed: an aero list, brakes as one number, three corners, a corner missing, not numbers.
        self.assertEqual(lmu.parse_wearables({"wearables": {"body": {"aero": [0, 0, 0, 0]}, "brakes": 0,
                                                            "suspension": [0, 0, 0, 0]}}),
                         {"aero": None, "suspension": [0.0] * 4, "brakes": None})
        for bad in ([0, 0, 0], {"FL": 1, "FR": 1, "RL": 1}, [1, 1, "x", 1], [1, True, 1, 1], [1, -1, 1, 1],
                    [1, float("nan"), 1, 1], [1, float("inf"), 1, 1]):
            self.assertIsNone(lmu.parse_wearables({"wearables": {"brakes": bad}}), bad)

    def test_no_wearables_at_all(self):
        for screen in (None, [], "x", {}, {"pitStopTimes": {}}, {"wearables": None}, {"wearables": []},
                       {"wearables": {}}, {"wearables": {"body": {}, "brakes": None}}):
            self.assertIsNone(lmu.parse_wearables(screen), screen)

    def test_read_from_the_screen_already_asked_for_every_ten_seconds(self):
        rows = {key: (path, every, keep) for key, path, _parse, every, keep in lmu._WebApi.FETCHES}
        self.assertEqual(rows["condition"][0], rows["pit_times"][0])        # the same RepairAndRefuel GET
        self.assertEqual(rows["condition"][1:], (2, 30.0))
        self.assertEqual(lmu._WebApi.CYCLE_S * rows["condition"][1], 10.0)
        self.assertNotIn(rows["condition"][0], lmu._WebApi.FAST_PATHS)      # not once a second in the pits

    def test_an_estimate_without_its_damage_part_is_nothing_to_repair(self):
        self.assertEqual(lmu.parse_menu_repair({"fuel": 5.68, "tires": 0.0, "total": 6.15, "ve": 6.15}), 0.0)
        self.assertEqual(lmu.parse_menu_repair({"total": 6.15, "damage": None}), 0.0)
        self.assertEqual(lmu.parse_menu_repair({"total": 30.2, "damage": 24.0}), 24.0)
        for nonsense in ({}, {"fuel": 5.68}, {"total": "x"}, {"total": -1}, {"total": 6.15, "damage": "soon"}):
            self.assertIsNone(lmu.parse_menu_repair(nonsense), nonsense)


@unittest.skipUnless(WINDOWS, "the game and its shared memory are Windows only")
class SourceTests(unittest.TestCase):
    def setUp(self):
        import os
        import test_lmu_source as lmu_tests
        self.lmu_tests = lmu_tests
        self.game = lmu_tests.FakeGame(f"RaceEngineerTest_damage_{os.getpid()}_{id(self)}")
        self.addCleanup(self.game.close)
        self.me, self.tele = self.game.add_car(7, b"Test Driver", b"McLaren Custom Team 2025 #397", b"GT3", 1,
                                               player=True)
        self.tele.mFuel, self.tele.mFuelCapacity, self.tele.mVirtualEnergy = 60.0, 100.0, 0.80
        self.game.place_car(self.me, 600.0, 3)

    def source(self, pages):
        served = {**self.lmu_tests.WEB_API_PAGES, **pages}
        api = self.lmu_tests.FakeWebApi(served)
        self.addCleanup(api.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src = lmu.LmuSource(cache_dir=tmp.name, map_name=self.game.name, web_api_port=api.port)
        self.addCleanup(src.close)
        return src, api, served

    def wait(self, src, test, what):
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            if test(src._api.values()):
                return
            time.sleep(0.05)
        self.fail(f"{what} never came: {src._api.values()}")

    def test_the_condition_reaches_the_snapshot(self):
        screen = dict(self.lmu_tests.WEB_API_PAGES["/rest/garage/UIScreen/RepairAndRefuel"],
                      wearables={"body": {"aero": 0.0}, "brakes": [0.1, 0.2, 0.3, 0.4],
                                 "suspension": [0, 0, 0, 0]})
        src, api, _ = self.source({"/rest/garage/UIScreen/RepairAndRefuel": screen})
        self.game.publish(500.0)
        first = src.poll()
        self.assertNotIn("condition", first.extra)                           # not read yet
        self.wait(src, lambda v: "condition" in v and "pit_times" in v, "the condition")
        s = src.poll()
        self.assertEqual(s.extra["condition"], {"aero": 0.0, "suspension": [0.0] * 4, "brakes": [0.1, 0.2, 0.3, 0.4]})
        self.assertIsNotNone(s.extra["pit_times"])                           # the same answer serves both
        self.assertEqual(api.methods, {"GET"})

    def test_a_screen_without_wearables_gives_none(self):
        src, _api, _ = self.source({})
        self.game.publish(500.0)
        src.poll()
        self.wait(src, lambda v: "pit_times" in v, "the pit times")
        self.assertNotIn("condition", src.poll().extra)

    def test_the_repair_seconds_clear_when_the_estimate_drops_the_damage_part(self):
        est = {"damage": 24.0, "fuel": 5.68, "tires": 0.0, "total": 30.2, "ve": 6.15}
        src, _api, served = self.source({"/rest/strategy/pitstop-estimate": est})
        self.game.publish(500.0)
        src.poll()
        self.wait(src, lambda v: v.get("menu_repair_s") == 24.0, "the repair")
        self.assertEqual(src.poll().extra["pit_repair_s"], 24.0)
        # The stop repaired the car and the estimate no longer has a damage part at all.
        served["/rest/strategy/pitstop-estimate"] = {"fuel": 5.68, "tires": 0.0, "total": 6.15, "ve": 6.15}
        src._api.set_fast(True)                                              # in the pit lane: read every second
        self.wait(src, lambda v: v.get("menu_repair_s") == 0.0, "the repair cleared")
        self.assertEqual(src.poll().extra["pit_repair_s"], 0.0)


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")

    def test_the_pit_screen_shows_the_condition_plainly(self):
        draw = self.pit[self.pit.index("function drawCondition"):]
        draw = draw[:draw.index("\n}\n") if "\n}\n" in draw else draw.index("\r\n}\r\n")]
        self.assertIn("scale not known", draw)
        self.assertNotIn("%", draw)                                          # never a percentage
        self.assertNotIn("worn", draw.lower())
        self.assertIn("drawCondition(s)", self.pit)
        # Above the buttons, so they never move for it.
        self.assertLess(self.pit.index('<div id="cond"></div>'), self.pit.index('<div id="actions">'))

    def test_the_pit_screen_shows_the_cost(self):
        cost = self.pit[self.pit.index("function costText"):]
        self.assertIn("'repair at the stop'", cost)
        self.assertIn("'not worth repairing'", cost)
        self.assertIn("' after the stop: '", cost)


if __name__ == "__main__":
    unittest.main()
