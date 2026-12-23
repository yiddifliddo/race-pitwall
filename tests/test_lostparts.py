"""Lost parts (lostparts.py) and what the app does with one: the damage, the call, the screens and the stop.

No game, no server, no sound: the watch is fed made-up wheel and bodywork flags, and the Engineer
made-up snapshots.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import lostparts
from race_engineer.engineer import Engineer
from race_engineer.lostparts import LostPartWatch, lost_text, lost_words
from race_engineer.model import CarSnap, Snapshot
from race_engineer.pitcalls import PitCalls, StopBox, next_stop, take_words
from race_engineer.radio import Radio
from race_engineer.stoptime import REPAIR_S_PER_DENT, log_repair_rates

WEB = Path(__file__).resolve().parent.parent / "race_engineer" / "web"
OFF = [False] * 4


class WatchTests(unittest.TestCase):
    def test_a_wheel_off_is_lost_at_once(self):
        w = LostPartWatch()
        self.assertIsNone(w.update(10.0, False, None, OFF, False))
        self.assertEqual(w.update(10.1, False, None, [True, False, False, False], False),
                         {"wheels": ["FL"], "bodywork": False, "n": 1})

    def test_the_bodywork_off_is_lost_at_once(self):
        w = LostPartWatch()
        self.assertEqual(w.update(5.0, False, None, OFF, True), {"wheels": [], "bodywork": True, "n": 1})

    def test_flags_given_as_numbers_and_nothing_given(self):
        self.assertEqual(LostPartWatch().update(1.0, False, None, [0, 0, 1, 0], 0)["wheels"], ["RL"])
        self.assertEqual(LostPartWatch().update(1.0, False, None, None, 1)["bodywork"], True)
        self.assertIsNone(LostPartWatch().update(1.0, False, None, None, None))          # iRacing, the simulator
        self.assertIsNone(LostPartWatch().update(1.0, False, None, "nonsense", "x"))

    def test_never_in_the_pits(self):
        w = LostPartWatch()
        self.assertIsNone(w.update(1.0, True, None, [True, False, False, False], True))
        self.assertEqual(w.update(2.0, False, None, [True, False, False, False], True)["n"], 1)   # out on the track

    def test_never_at_the_monitor_nor_with_the_ai_driving(self):
        w = LostPartWatch()
        self.assertIsNone(w.update(1.0, False, "monitor", [True, False, False, False], True))
        self.assertIsNone(w.update(2.0, False, "ai", [True, False, False, False], True))
        # Back in the car with the wheel still off: found then.
        self.assertEqual(w.update(3.0, False, None, [True, False, False, False], False)["wheels"], ["FL"])
        # A moment at the monitor lets nothing go.
        self.assertEqual(w.update(30.0, False, "monitor", OFF, False)["wheels"], ["FL"])

    def test_cleared_by_the_repair_in_the_pits_and_not_by_the_pit_lane_alone(self):
        w = LostPartWatch()
        w.update(1.0, False, None, [False, True, False, False], True)
        self.assertEqual(w.update(50.0, True, None, [False, True, False, False], True)["n"], 1)   # still off
        self.assertEqual(w.update(60.0, True, None, OFF, True), {"wheels": [], "bodywork": True, "n": 1})
        self.assertIsNone(w.update(61.0, True, None, OFF, False))                          # repaired

    def test_out_on_the_track_a_flag_off_for_a_while_lets_it_go(self):
        w = LostPartWatch()
        w.update(1.0, False, None, [True, False, False, False], False)
        self.assertIsNotNone(w.update(2.0, False, None, OFF, False))
        self.assertIsNotNone(w.update(2.0 + lostparts.CLEAR_S - 1.0, False, None, OFF, False))
        self.assertIsNone(w.update(2.0 + lostparts.CLEAR_S, False, None, OFF, False))
        # On again for a moment between restarts the clock.
        w = LostPartWatch()
        w.update(1.0, False, None, OFF, True)
        w.update(2.0, False, None, OFF, False)
        w.update(8.0, False, None, OFF, True)
        self.assertIsNotNone(w.update(15.0, False, None, OFF, False))

    def test_each_part_lost_is_a_new_episode(self):
        w = LostPartWatch()
        w.update(1.0, False, None, [True, False, False, False], False)
        w.update(2.0, False, None, [True, False, False, False], False)
        self.assertEqual(w.n, 1)
        self.assertEqual(w.update(3.0, False, None, [True, False, False, False], True)["n"], 2)
        self.assertEqual(w.update(4.0, False, None, [True, False, True, False], True),
                         {"wheels": ["FL", "RL"], "bodywork": True, "n": 3})

    def test_the_words(self):
        self.assertEqual(lost_words(["FL"], False), "You've lost the front left wheel. Box.")
        self.assertEqual(lost_words([], True), "Bodywork off: heavy damage. Box this lap.")
        self.assertEqual(lost_words(["FL", "RL"], True),
                         "You've lost the front left and rear left wheels. Bodywork off: heavy damage. Box.")
        self.assertEqual(lost_text(["RR"], False), "rear right wheel lost")
        self.assertEqual(lost_text([], True), "bodywork off, heavy damage")
        self.assertEqual(lost_text(["RR"], True), "rear right wheel lost, bodywork off")


class DamageStateTests(unittest.TestCase):
    @staticmethod
    def dmg(lost=None, per_dent=None, **extra):
        return Engineer._damage_state(SimpleNamespace(extra={"game": "lmu", **extra}), per_dent, lost)

    def test_a_part_off_is_major_damage_with_no_dents_at_all(self):
        d = self.dmg({"wheels": ["FL"], "bodywork": False, "n": 1}, damage=0, repair_set=True)
        self.assertEqual((d["major"], d["lost_wheels"], d["lost_bodywork"], d["lost_n"]), (True, ["FL"], False, 1))
        # Nothing from the game: at least LOST_REPAIR_DENTS dent points of repair.
        self.assertEqual((d["repair_s"], d["repair_from"]), (REPAIR_S_PER_DENT * lostparts.LOST_REPAIR_DENTS, "estimate"))
        learnt = self.dmg({"wheels": [], "bodywork": True, "n": 1}, (10.0, "learnt"), damage=1)
        self.assertEqual((learnt["repair_s"], learnt["per_dent_from"]), (40.0, "learnt"))

    def test_more_dents_than_that_count_as_ever_and_the_games_figure_wins(self):
        lost = {"wheels": [], "bodywork": True, "n": 1}
        self.assertEqual(self.dmg(lost, damage=6)["repair_s"], 6 * REPAIR_S_PER_DENT)
        game = self.dmg(lost, damage=2, repair_set=True, pit_menu_repair_s=30.0)
        self.assertEqual((game["repair_s"], game["repair_from"], game["major"]), (30.0, "game", True))

    def test_nothing_lost_changes_nothing(self):
        self.assertIsNone(self.dmg(None, damage=0))
        self.assertNotIn("major", self.dmg(None, damage=3))
        self.assertNotIn("major", self.dmg({"wheels": [], "bodywork": False, "n": 0}, damage=3))

    def test_another_game_gets_the_same_rule(self):
        d = Engineer._damage_state(SimpleNamespace(extra={}), None, {"wheels": ["RR"], "bodywork": False, "n": 1})
        self.assertEqual((d["major"], d["repair_s"]), (True, REPAIR_S_PER_DENT * lostparts.LOST_REPAIR_DENTS))


def stop(lap, **kw):
    return dict({"lap": lap, "add_l": 40.0, "energy_to_pct": None, "new_tyres": False, "est_stop_s": 60}, **kw)


def make_state(lap=7, in_pit=False, wheels=(), bodywork=False, n=1, punctured=(), next_lap=20, take=None,
               in_car=True):
    plan = {"id": "A", "key": "long", "name": "Run long", "stop_count": 1, "tyre_risk": False,
            "stops": [take or stop(next_lap)]}
    state = {"session": {"elapsed_s": 100.0, "finished": False, "race": True, "in_car": in_car},
             "player": {"id": 1, "lap": lap, "in_pit": in_pit}, "cars": [{"id": 1, "frac": 0.3}],
             "plans": [plan], "call": {"recommended": "A"}, "guide": None,
             "tyres": {"laps_left": None, "worst_wheel": None, "sets_used": 1, "failed": [],
                       "punctured": list(punctured)},
             "damage": None}
    if wheels or bodywork:
        state["damage"] = {"level": 2, "repair_s": 44.0, "repair_from": "estimate", "major": True,
                           "lost_wheels": list(wheels), "lost_bodywork": bodywork, "lost_n": n}
    state["next_stop"] = next_stop(state)
    return state


class CallTests(unittest.TestCase):
    def run_calls(self, calls, t=100.0, **kw):
        said = []
        for i in range(6):
            state = make_state(**kw)
            state["session"]["elapsed_s"] = t + i * 0.5
            said += calls.update(state)
        return said

    def test_a_wheel_off_said_once_at_once_with_the_box_call(self):
        calls = PitCalls()
        take = stop(7, repair=True, repair_s=44)
        said = calls.update(make_state(lap=7, wheels=["FL"], take=take))       # at once: no settling
        self.assertEqual(said, ["You've lost the front left wheel. Box. Fuel, 40 litres. Keep These Tyres. "
                                "Repair the damage."])
        self.assertTrue(said[0].urgent)
        self.assertEqual(self.run_calls(calls, t=101.0, lap=7, wheels=["FL"], take=take), [])     # once

    def test_the_bodywork_off(self):
        said = PitCalls().update(make_state(lap=7, bodywork=True, take=stop(7, repair=True)))
        self.assertEqual(said, ["Bodywork off: heavy damage. Box this lap. Fuel, 40 litres. Keep These Tyres. "
                                "Repair the damage."])

    def test_with_the_stop_not_this_lap_it_is_the_words_alone(self):
        self.assertEqual(PitCalls().update(make_state(lap=7, wheels=["RR"])), ["You've lost the rear right wheel. Box."])
        self.assertEqual(PitCalls().update(make_state(lap=7, bodywork=True)), ["Bodywork off: heavy damage. Box this lap."])

    def test_a_lap_the_driver_stays_out_on_still_gets_its_box_call(self):
        calls = PitCalls()
        self.assertEqual(len(self.run_calls(calls, lap=7, bodywork=True, take=stop(7, repair=True))), 1)
        said = self.run_calls(calls, t=200.0, lap=8, bodywork=True, take=stop(8, repair=True))
        self.assertEqual(said, ["Box this lap. Fuel, 40 litres. Keep These Tyres. Repair the damage."])

    def test_something_more_lost_later_is_said_again(self):
        calls = PitCalls()
        self.run_calls(calls, lap=7, wheels=["FL"], n=1)
        said = self.run_calls(calls, t=110.0, lap=7, wheels=["FL"], bodywork=True, n=2)
        self.assertEqual(said, ["You've lost the front left wheel. Bodywork off: heavy damage. Box."])

    def test_never_in_the_pit_lane_nor_at_the_monitor(self):
        self.assertEqual(self.run_calls(PitCalls(), lap=7, in_pit=True, wheels=["FL"]), [])
        self.assertEqual(self.run_calls(PitCalls(), lap=7, in_car=False, wheels=["FL"]), [])

    def test_a_puncture_at_the_same_moment_is_named_in_it_once(self):
        calls = PitCalls()
        said = self.run_calls(calls, lap=7, bodywork=True, punctured=["RR"], take=stop(7, repair=True))
        self.assertEqual(said, ["Bodywork off: heavy damage. Puncture, rear right. Box this lap. Fuel, 40 litres. "
                                "Keep These Tyres. Repair the damage."])

    def test_a_puncture_or_failed_tyre_on_the_wheel_that_is_off_is_not_called(self):
        calls, said = PitCalls(), []
        for i in range(10):
            state = make_state(lap=7, wheels=["FL"], punctured=["FL"])
            state["session"]["elapsed_s"] = 100.0 + i * 0.5
            state["tyres"]["failed"] = ["FL"]
            said += calls.update(state)
        self.assertEqual(said, ["You've lost the front left wheel. Box."])

    def test_the_stop_box_and_the_words_carry_the_repair(self):
        self.assertTrue(take_words(stop(7, repair=True)).endswith("Repair the damage."))
        state = make_state(lap=7, bodywork=True, take=stop(7, repair=True))
        card = StopBox().update(state)
        self.assertEqual((card["head"], card["repair"]), ("BOX THIS LAP", True))
        self.assertFalse(StopBox().update(make_state(lap=7, take=stop(7)))["repair"])

    def test_the_gap_call_keeps_quiet(self):
        self.assertTrue(Radio._stop_near(make_state(lap=7, wheels=["FL"])))


class Car:
    """A made-up LMGT3 on Mediums round a 5 km track for an Engineer, twenty updates a lap."""

    def __init__(self, eng, calls=None, race_s=3600.0, fuel=90.0):
        self.eng, self.calls, self.said = eng, calls, []
        self.race_s, self.fuel = race_s, fuel
        self.tread = [100.0] * 4
        self.laps, self.et, self.lap_start, self.last = 0, 0.0, 0.0, None
        self.in_pit = False
        self.wheels = [False] * 4
        self.body = False
        self.flat = [False] * 4
        self.dents = 0
        self.in_realtime = True
        self.state = None

    def frame(self, frac):
        me = CarSnap(id=1, number="94", driver="You", cls="LMGT3", place=1, laps=self.laps, lap_frac=frac, x=0.0,
                     y=0.0, speed_kph=0.0 if self.in_pit else 200.0, in_pit=self.in_pit, last_lap_s=self.last,
                     best_lap_s=self.last, lap_start_s=self.lap_start)
        snap = Snapshot(elapsed_s=self.et, time_left_s=max(0.0, self.race_s - self.et), flag="green",
                        yellow_sectors=[False] * 3, cars=[me], player_id=1, fuel_l=self.fuel, fuel_capacity_l=100.0,
                        energy_pct=None, track_name="Test Ring", track_length_m=5000.0,
                        tyre_tread_pct=list(self.tread), tyre_compound="Medium",
                        extra={"game": "lmu", "compounds_available": ["Medium", "Wet"], "damage": self.dents,
                               "repair_set": True, "in_realtime": self.in_realtime,
                               "wheel_detached": list(self.wheels), "part_detached": self.body,
                               "tyre_flat": list(self.flat)})
        self.state = self.eng.update(snap)
        if self.calls:
            self.said += self.calls.update(self.state)
        return self.state

    def part(self, upto, start=0.0, lap_s=100.0, burn=3.0):
        for step in range(round(start * 20), round(upto * 20)):
            frac = step / 20
            self.et = self.lap_start + frac * lap_s
            self.frame(frac)
            self.fuel -= burn / 20
            self.tread = [t - 0.05 for t in self.tread]
        return self.state

    def lap(self, lap_s=100.0, burn=3.0, start=0.0):
        self.part(1.0, start, lap_s, burn)
        self.laps += 1
        self.lap_start += lap_s
        self.et = self.lap_start
        self.last = lap_s
        return self.state


class EngineerTests(unittest.TestCase):
    def setUp(self):
        self.calls = PitCalls()
        self.car = Car(Engineer(log_dir=None), calls=self.calls)
        for _ in range(4):
            self.car.lap()
        self.before = self.car.part(0.2)
        self.assertIsNone(self.before["damage"])
        self.assertGreater(self.before["next_stop"]["lap"] or 99, 5)       # no stop this lap before it

    def into_the_pits(self, start=0.5):
        car = self.car
        car.part(0.95, start=start)
        car.in_pit = True
        car.part(1.0, start=0.95)
        car.laps, car.lap_start, car.et = car.laps + 1, car.lap_start + 100.0, car.lap_start + 100.0
        return car.frame(0.0)

    def test_a_wheel_off_is_called_shown_and_planned_for_and_cleared_by_the_repair(self):
        car = self.car
        car.wheels[0] = True
        state = car.part(0.3, start=0.2)
        d = state["damage"]
        self.assertEqual((d["major"], d["lost_wheels"], d["lost_bodywork"]), (True, ["FL"], False))
        self.assertEqual(d["repair_s"], REPAIR_S_PER_DENT * lostparts.LOST_REPAIR_DENTS)
        self.assertEqual(state["call"]["headline"], "Box this lap: front left wheel lost.")
        ns = state["next_stop"]
        self.assertEqual((ns["phase"], ns["lap"], ns["laps_until"], ns["lost"]),
                         ("box", 5, 0, {"wheels": ["FL"], "bodywork": False}))
        self.assertTrue(ns["take"]["repair"])
        self.assertEqual(ns["take"]["repair_s"], round(d["repair_s"]))
        self.assertTrue(ns["setup"]["words"].endswith("Repair the damage."), ns["setup"]["words"])
        self.assertTrue(ns["countdown"]["repair"])
        # The plans carry the repair at their first stop.
        firsts = [p["stops"][0] for p in state["plans"] if p["stops"]]
        self.assertTrue(firsts and all(st.get("repair_s") == round(d["repair_s"]) for st in firsts))
        said = [s for s in car.said if "wheel" in s]
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("You've lost the front left wheel. Box. "), said[0])
        self.assertTrue(said[0].endswith("Repair the damage."), said[0])
        self.assertFalse(any(s.startswith("Box this lap.") for s in car.said))            # not twice
        self.assertNotIn("slick", said[0].lower())

        # Into the pits: no call there; the repair puts the wheel back; out again and it is gone.
        car.part(0.95, start=0.3)
        car.in_pit = True
        n = len(car.said)
        car.part(1.0, start=0.95)
        car.laps, car.lap_start, car.et = car.laps + 1, car.lap_start + 100.0, car.lap_start + 100.0
        pit = car.frame(0.0)
        self.assertTrue(pit["damage"]["major"])                                         # not repaired yet
        self.assertTrue(pit["next_stop"]["take"]["repair"])                             # "This stop" repairs it
        car.wheels[0] = False
        car.et += 30.0
        in_box = car.frame(0.02)
        self.assertIsNone(in_box["damage"])
        self.assertFalse(any("wheel" in s for s in car.said[n:]))
        car.in_pit = False
        car.et += 10.0
        out = car.frame(0.05)
        self.assertIsNone(out["damage"])
        self.assertNotIn("lost", out["call"]["headline"].lower())
        self.assertNotIn("lost", out["next_stop"])

    def test_the_bodywork_off(self):
        car = self.car
        car.dents, car.body = 2, True
        state = car.part(0.3, start=0.2)
        self.assertEqual(state["call"]["headline"], "Box this lap: bodywork off, heavy damage.")
        self.assertTrue(state["damage"]["lost_bodywork"])
        self.assertEqual([s for s in car.said if s.startswith("Bodywork off")],
                         [f"Bodywork off: heavy damage. Box this lap. {state['next_stop']['setup']['words']}"])

    def test_never_at_the_monitor(self):
        car = self.car
        car.in_realtime = False
        car.wheels[1] = True
        state = car.part(0.4, start=0.2)
        self.assertIsNone(state["damage"])
        self.assertFalse(any("wheel" in s for s in car.said))
        car.in_realtime = True                                         # back in the car, still off: found now
        state = car.part(0.5, start=0.4)
        self.assertEqual(state["damage"]["lost_wheels"], ["FR"])
        self.assertEqual(len([s for s in car.said if s.startswith("You've lost the front right wheel. Box.")]), 1)

    def test_in_the_pits_with_the_part_still_off_this_stop_repairs_it(self):
        self.car.body = True
        self.car.part(0.5, start=0.2)
        pit = self.into_the_pits()
        self.assertTrue(pit["damage"]["major"])
        self.assertEqual(pit["next_stop"]["phase"], "pit")
        self.assertTrue(pit["next_stop"]["countdown"]["repair"])
        # The repair puts it back in the box, and the car leaves: the stop's record says a part was off.
        car = self.car
        car.body = False
        car.et += 30.0
        car.frame(0.02)
        car.in_pit = False
        car.et += 10.0
        out = car.frame(0.05)
        self.assertIsNone(out["damage"])
        stops = car.eng.pitstops.stops
        self.assertEqual(len(stops), 1)
        self.assertIs(stops[-1]["lost_part"], True)

    def test_a_stop_made_with_a_part_off_teaches_no_repair_rate(self):
        # A repaired stop of 3 dents that stood 33 s more than the game's figure without the repair:
        # 11 s a dent, learnt; with a wheel or the bodywork off as well, nothing is learnt from it,
        # in this session (_learn_repair) or later from the saved logs (stoptime.log_repair_rates).
        eng = self.car.eng
        snap = SimpleNamespace(extra={"game": "lmu"})
        player = SimpleNamespace(cls="LMGT3")
        rec = {"repaired": True, "still_s": 53.0, "menu_base_s": 20.0, "damage_before": 3, "entry_seen": True}
        eng._learn_repair(snap, player, dict(rec, lost_part=True))
        self.assertEqual(eng.repair_rates._session.get("LMGT3") or [], [])
        eng._learn_repair(snap, player, dict(rec, lost_part=False))
        self.assertEqual(eng.repair_rates._session.get("LMGT3"), [11.0])
        self.assertEqual(log_repair_rates([{"lap": 9, "stops": [dict(rec, lap=9, lost_part=True)]}]), [])
        self.assertEqual(log_repair_rates([{"lap": 9, "stops": [dict(rec, lap=9)]}]), [11.0])

    def test_a_locked_plan_counts_down_to_the_repair_stop(self):
        car = self.car
        plan = car.state["plans"][0]
        self.assertIsNotNone(car.eng.select_plan(plan["id"]))
        self.assertGreater(car.part(0.3, start=0.2)["guide"]["stop_lap"], 5)
        car.body = True
        state = car.part(0.5, start=0.3)
        g, ns = state["guide"], state["next_stop"]
        self.assertEqual((g["phase"], g["headline"], g["stop_lap"], g["laps_until"]), ("box", "BOX THIS LAP", 5, 0))
        self.assertTrue(g["take"]["repair"])
        self.assertEqual((ns["source"], ns["lap"]), ("locked", 5))
        pit = self.into_the_pits()
        self.assertTrue(pit["guide"]["take"]["repair"])

    def test_with_a_puncture_too_it_is_the_one_stop(self):
        car = self.car
        car.flat[0] = True
        car.body = True
        state = car.part(0.3, start=0.2)
        ns = state["next_stop"]
        self.assertEqual((ns["phase"], ns["lap"], ns["puncture"]), ("box", 5, ["FL"]))
        self.assertTrue(ns["take"]["repair"])
        self.assertEqual(ns["setup"]["tyres"], "Front Mediums. Keep Rears")
        said = [s for s in car.said if s.startswith("Bodywork off")]
        self.assertEqual(said, [f"Bodywork off: heavy damage. Puncture, front left. Box this lap. {ns['setup']['words']}"])
        self.assertFalse(any(s.startswith("Puncture") for s in car.said))

    def test_with_no_burn_figure_the_stop_is_the_repair_alone(self):
        car = Car(Engineer(log_dir=None), calls=PitCalls())
        car.part(0.2)                                                  # lap 1: nothing measured yet
        car.body = True
        ns = car.part(0.4, start=0.2)["next_stop"]
        self.assertEqual((ns["phase"], ns["lap"], ns["laps_until"]), ("box", 1, 0))
        self.assertTrue(ns["take"]["fuel_unknown"] and ns["take"]["repair"])
        self.assertEqual((ns["setup"]["fuel"], ns["setup"]["words"]), ("", "Repair the damage."))
        self.assertEqual(ns["take"]["repair_s"], round(REPAIR_S_PER_DENT * lostparts.LOST_REPAIR_DENTS))
        self.assertEqual([s for s in car.said if s.startswith("Bodywork off")],
                         ["Bodywork off: heavy damage. Box this lap. Repair the damage."])
        self.assertFalse(any("No fuel" in s for s in car.said))

    def test_normal_running_gives_nothing(self):
        car = self.car
        for _ in range(3):
            car.lap()
        self.assertIsNone(car.state["damage"])
        self.assertFalse(any("wheel" in s or "Bodywork" in s for s in car.said))


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        cls.tabs = (WEB / "tabs.js").read_text(encoding="utf-8")

    def test_the_pit_screen_calls_it_first_and_not_in_the_pits(self):
        call = self.pit[self.pit.index("function drawCall"):]
        self.assertIn("!p.in_pit ? lostText(s.damage) : ''", call)
        self.assertLess(call.index("else if (gone)"), call.index("else if (punct.length)"))
        self.assertIn("head = 'BOX THIS LAP'; sub = gone", call)
        # A puncture on the wheel that is off is not named as well (the voice leaves it out too).
        self.assertIn("const more = punct.filter(w => !((s.damage || {}).lost_wheels || []).includes(w));", call)
        self.assertIn("sub = gone + (more.length ? ' ' + punctText(more) + '.' : '')", call)
        self.assertIn("'Bodywork off: heavy damage.'", self.pit)

    def test_main_and_the_tabs_show_it(self):
        self.assertIn("(s.damage.lost_wheels || []).includes(w)", self.main)
        self.assertIn("' · WHEEL LOST'", self.main)
        self.assertIn("if ((down || off) && !hit) d.className += ' hit';", self.main)       # marked as a hit is
        # The tyre line says it first, out on the track.
        line = self.main[self.main.index("$('t-line1').textContent"):]
        self.assertIn(": lostText(s.damage) && !s.player.in_pit ? `${lostText(s.damage)}. Box this lap: the stop repairs it.`", line)
        self.assertLess(line.index("lostText(s.damage)"), line.index("(t.punctured || []).length"))
        self.assertIn("c.repair ? 'Repair' : ''", self.main)
        self.assertIn("const gone = lostText(dmg);", self.main)
        self.assertLess(self.tabs.index("s.damage.major"), self.tabs.index("s.tyres.punctured"))


if __name__ == "__main__":
    unittest.main()
