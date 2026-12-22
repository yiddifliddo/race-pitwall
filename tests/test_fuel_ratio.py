"""The fuel ratio: Le Mans Ultimate cars with virtual energy whose pit menu has no fuel item.

The driver sets an energy target and a FUEL RATIO in the pit menu, and the game fills the
tank to target % x ratio litres. Facts from the game (Watkins Glen GT3, 11 December 2026):
the race started on 100% energy x ratio 0.96 = 96 L of a 120 L tank; the race's measured
burn was 2.844 L and 3.018% a lap; the game's stop estimate split a stop into fuel 5.68 s
and energy 6.15 s with a total of 6.15 s (the longer of the two, not the sum).
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import lmu_source as lmu
from race_engineer.engineer import Engineer
from race_engineer.pitcalls import PitCalls, next_stop, take_words
from race_engineer.plans import RESERVE_LAPS, Assumptions, build_plans, stint_ratio
from race_engineer.simulator import Simulator

DATA = Path(__file__).resolve().parent / "data"
WEB = Path(__file__).resolve().parents[1] / "race_engineer" / "web"
WG_FUEL, WG_ENERGY = 2.844, 3.018           # Watkins Glen race, a lap


def menu_item(name, texts, current):
    return {"PMC Value": 1, "currentSetting": current, "default": 0, "name": name,
            "settings": [{"text": t} for t in texts]}


class ParsePitMenuTests(unittest.TestCase):
    def test_the_gt3_menu_as_the_game_sent_it(self):
        menu = json.loads((DATA / "lmu_pit_menu_gt3.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(lmu.parse_pit_menu(menu), {"fuel_item": False, "fuel_ratio": 0.96, "fuel_ratio_max": 1.2,
                                                    "energy_target_pct": 100})

    def test_the_value_is_read_from_the_setting_text_not_worked_out_from_the_index(self):
        menu = [menu_item("FUEL RATIO:", ["0.50", "0.75", "1.00"], 1),
                menu_item("VIRTUAL ENERGY:", ["40% 13 laps", "85% 28 laps"], 1)]
        self.assertEqual(lmu.parse_pit_menu(menu), {"fuel_item": False, "fuel_ratio": 0.75, "fuel_ratio_max": 1.0,
                                                    "energy_target_pct": 85})

    def test_a_car_without_virtual_energy_has_a_fuel_item(self):
        menu = [menu_item("DAMAGE:", ["Do Not Repair"], 0), menu_item("FUEL:", ["+0.0L", "+1.0L"], 1)]
        self.assertEqual(lmu.parse_pit_menu(menu), {"fuel_item": True, "fuel_ratio": None, "fuel_ratio_max": None,
                                                    "energy_target_pct": None})

    def test_the_menu_nested_in_the_repair_and_refuel_screen(self):
        nested = {"pitMenu": {"pitMenu": [menu_item("FUEL RATIO:", ["0.95", "0.96"], 0)]}, "fuelInfo": {}}
        self.assertEqual(lmu.parse_pit_menu(nested)["fuel_ratio"], 0.95)

    def test_missing_or_broken_items_are_tolerated(self):
        for current in (5, -1, None, "1", True):
            menu = [menu_item("FUEL RATIO:", ["0.95", "0.96"], current), menu_item("VIRTUAL ENERGY:", ["50% 9 laps"], 0)]
            out = lmu.parse_pit_menu(menu)
            self.assertIsNone(out["fuel_ratio"], current)
            self.assertEqual(out["energy_target_pct"], 50)
        self.assertIsNone(lmu.parse_pit_menu([menu_item("FUEL RATIO:", ["a lot"], 0)])["fuel_ratio"])
        self.assertIsNone(lmu.parse_pit_menu([menu_item("VIRTUAL ENERGY:", ["250% 99 laps"], 0)])["energy_target_pct"])
        for nonsense in (None, {}, [], "menu", {"pitMenu": "x"}, [1, 2, 3], [{"no": "name"}]):
            self.assertIsNone(lmu.parse_pit_menu(nonsense), nonsense)


class StintRatioTests(unittest.TestCase):
    def ratio(self, energy=100, lap_ratio=None, cap=120.0, top=None):
        return stint_ratio(energy_to_pct=energy, fuel_per_lap=WG_FUEL, energy_per_lap=WG_ENERGY,
                           lap_ratio=lap_ratio, capacity_l=cap, ratio_max=top)

    def test_watkins_glen_needs_0_95(self):
        # 2.844 / 3.018 = 0.942 L per 1%, plus fuel for 0.15 of a lap over a full stint: 0.947, so 0.95.
        self.assertEqual(self.ratio(), (0.95, False))
        # That is fuel for longer than the energy lasts, by at least the reserve.
        fuel_laps, energy_laps = 100 * 0.95 / WG_FUEL, 100 / WG_ENERGY
        self.assertGreaterEqual(fuel_laps - energy_laps, RESERVE_LAPS)

    def test_the_thirstiest_lap_sets_the_ratio(self):
        self.assertEqual(self.ratio(lap_ratio=0.961), (0.97, False))      # up to the next 0.01
        self.assertEqual(self.ratio(lap_ratio=0.93), (0.95, False))       # the reserve still applies

    def test_a_short_last_stint_needs_a_higher_ratio_for_the_same_reserve(self):
        r, capped = self.ratio(energy=20)
        self.assertEqual((r, capped), (0.97, False))                      # 0.942 + 0.15 x 2.844 / 20
        self.assertGreaterEqual(20 * r / WG_FUEL - 20 / WG_ENERGY, RESERVE_LAPS - 1e-9)

    def test_never_above_the_menu_or_a_full_tank(self):
        self.assertEqual(self.ratio(cap=90.0), (0.9, True))               # 100% x 0.90 fills a 90 L tank
        self.assertEqual(self.ratio(lap_ratio=1.5), (1.2, True))          # the top of the menu
        self.assertEqual(self.ratio(lap_ratio=1.1, top=1.05), (1.05, True))


class PlanTests(unittest.TestCase):
    RACE = dict(current_lap=10, lap_frac=0.5, laps_to_finish=40.5, fuel_l=50.0, fuel_per_lap=WG_FUEL,
                capacity_l=120.0, energy_pct=52.0, energy_per_lap=WG_ENERGY)

    def test_each_stop_gives_energy_ratio_and_the_litres_that_follow(self):
        plans = build_plans(**self.RACE, fuel_ratio_lap=0.95)
        self.assertTrue(plans)
        for plan in plans:
            self.assertTrue(plan["stops"])
            for stop in plan["stops"]:
                self.assertIsNotNone(stop["fuel_ratio"])
                filled = min(120.0, stop["energy_to_pct"] * stop["fuel_ratio"])
                if stop["add_l"] > 0:                      # the game never drains the tank
                    self.assertAlmostEqual(stop["fuel_after_l"], filled, delta=0.051)
                else:
                    self.assertGreaterEqual(stop["fuel_after_l"], filled - 0.051)
        long = plans[0]
        last = long["stops"][-1]
        # The last stint only needs energy to the flag, and gets the ratio for that stint.
        self.assertLess(last["energy_to_pct"], 100)
        self.assertEqual(last["fuel_ratio"], stint_ratio(energy_to_pct=last["energy_to_pct"], fuel_per_lap=WG_FUEL,
                                                         energy_per_lap=WG_ENERGY, lap_ratio=0.95, capacity_l=120.0)[0])

    def test_a_car_with_a_fuel_item_is_planned_as_before(self):
        before = build_plans(**self.RACE)
        self.assertTrue(all(s["fuel_ratio"] is None and s["fuel_after_l"] is None for p in before for s in p["stops"]))
        self.assertEqual(build_plans(**self.RACE, fuel_ratio_lap=None), before)
        # No energy: no ratio, whatever is passed.
        plain = dict(self.RACE, energy_pct=None, energy_per_lap=None)
        self.assertEqual(build_plans(**plain, fuel_ratio_lap=0.95), build_plans(**plain))

    def test_the_stop_time_is_the_longer_of_fuel_and_energy_as_the_game_has_it(self):
        # The pit menu as it was: 81.29 L and 84.6% in the car, energy to 100% at ratio 0.96 = 96 L.
        game = Assumptions(pit_lane_loss_s=0.0, stationary_s=2.0, refuel_l_per_s=4.0, energy_pct_per_s=2.5)
        race = dict(self.RACE, lap_frac=0.9999, laps_to_finish=40.0001, fuel_l=81.29, energy_pct=84.6, assume=game)
        now = next(p for p in build_plans(**race, fuel_ratio_lap=0.96) if p["key"] == "now")
        stop = now["stops"][0]
        self.assertEqual((stop["energy_to_pct"], stop["fuel_ratio"], stop["fuel_after_l"]), (100, 0.96, 96.0))
        self.assertAlmostEqual(stop["add_l"], 14.7, places=1)
        self.assertAlmostEqual(2.0 + stop["add_l"] / 4.0, 5.68, places=1)   # the game's fuel time
        self.assertEqual(stop["est_stop_s"], 6)                              # the game's total: 6.15, the energy time

    def test_reaching_the_stop_is_checked_on_whichever_runs_out_first(self):
        # A 60 L tank: 100% energy would want 95 L, so the ratio is capped at 0.60 and fuel runs
        # out first. Every stint is then sized by fuel (60 / 2.844 = 21 laps), not energy (33).
        race = dict(self.RACE, capacity_l=60.0, fuel_l=55.0, energy_pct=100.0, current_lap=2, laps_to_finish=60.5)
        long = build_plans(**race, fuel_ratio_lap=0.95)[0]
        first, second = long["stops"][:2]
        self.assertEqual(second["fuel_after_l"], 60.0)
        self.assertLessEqual(second["in_laps"], 60.0 / WG_FUEL - RESERVE_LAPS + 1e-9)
        self.assertLessEqual(first["in_laps"], 55.0 / WG_FUEL - RESERVE_LAPS + 1e-9)

    def test_a_menu_whose_top_ratio_is_too_low_gets_more_energy_instead(self):
        # The menu stops at 0.50 but the car burns 1.47 L per 1%: target x 0.50 is all the fuel
        # there is, so a stint short of 100% energy has its target raised until the fuel lasts.
        # (Before, the last stops filled for energy only: 11 stops, the last one 3.5 L for 1.24 laps.)
        race = dict(current_lap=21, lap_frac=0.198, laps_to_finish=77.04, fuel_l=53.0, fuel_per_lap=3.614,
                    capacity_l=100.0, energy_pct=61.97, energy_per_lap=2.46, margin_laps=0.5)
        for plan in build_plans(**race, fuel_ratio_lap=1.514, fuel_ratio_max=0.5):
            pos, fuel = 20 + 0.198, 53.0
            for stop in plan["stops"]:
                self.assertLessEqual(stop["fuel_ratio"], 0.5)
                self.assertGreaterEqual(fuel - (stop["lap"] - pos) * 3.614, RESERVE_LAPS * 3.614 - 1e-6, plan["key"])
                fuel, pos = stop["fuel_after_l"], stop["lap"]
            self.assertGreaterEqual(fuel - (20 + 0.198 + 77.04 - pos) * 3.614, 0.0, plan["key"])   # to the flag
        self.assertEqual(build_plans(**race, fuel_ratio_lap=1.514, fuel_ratio_max=0.5)[0]["stop_count"], 5)


def run_sim(laps, fuel_ratio=0.45, lock=False, follow_ratio=True, seed=3):
    """A simulated 40-minute race in a car with a fuel ratio, up to the start of lap `laps`."""
    sim = Simulator(race_minutes=40, seed=seed, fuel_ratio=fuel_ratio, follow_ratio=follow_ratio)
    eng, calls = Engineer(log_dir=None), PitCalls()
    said, states, locked = [], [], False
    while True:
        sim.step(0.5)
        state = eng.update(sim.snapshot())
        sim.follow(eng.orders)
        if lock and not locked and state["plans"] and state["player"]["burn_laps"] >= 2:
            eng.select_plan("A")
            locked = True
        said += [(state["player"]["lap"], w) for w in calls.update(state)]
        states.append(state)
        if state["player"]["lap"] >= laps or state["session"]["finished"]:
            return sim, states, said


class EngineerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim, cls.states, cls.said = run_sim(40, lock=True)

    def test_the_ratio_is_measured_from_clean_laps(self):
        p = next(s for s in self.states if s["player"]["lap"] == 5)["player"]
        self.assertTrue(p["ratio_mode"])
        self.assertAlmostEqual(p["ratio_measured"], p["fuel_per_lap"] / p["energy_per_lap"], places=2)
        self.assertEqual(p["ratio_set"], 0.45)
        self.assertEqual(p["energy_target_set_pct"], 100)

    def test_a_low_ratio_is_said_in_words_with_the_ratio_to_set(self):
        s = next(s for s in self.states if s["player"]["lap"] == 5)
        p, take = s["player"], s["next_stop"]["take"]
        self.assertEqual(p["ratio_recommended"], take["fuel_ratio"])
        self.assertGreater(p["ratio_recommended"], 0.45)
        self.assertEqual(p["ratio_status"], "low")
        self.assertGreater(p["ratio_laps_short"], 0)
        self.assertEqual(p["ratio_advice"], f"Fuel runs out {p['ratio_laps_short']:.1f} laps before energy. "
                                            f"Set the fuel ratio to {p['ratio_recommended']:.2f}.")

    def test_the_whole_path_through_a_stop(self):
        # Box call with the ratio, one warning, the simulated driver sets the ratio, and the tank
        # is filled to energy x ratio.
        box = [w for _, w in self.said if w.startswith("Box this lap.")]
        self.assertTrue(box)
        self.assertRegex(box[0], r"^Box this lap\. Energy to \d+ percent(, \d+ laps)?\. Fuel ratio 0\.\d\d\. \d+ litres\. "
                                 r"(Keep These Tyres|All New Mediums)\.$")
        # Then where the car comes out, a call of its own: the simulated race has three classes, so the class place.
        # No car of the class has stopped yet: their tanks are only the latest they can stop, so it says so.
        after = [w for _, w in self.said][[w for _, w in self.said].index(box[0]) + 1]
        self.assertRegex(after, r"^Rejoin P\d+ in class( if the cars ahead stay out)?\.$")
        warn = [(lap, w) for lap, w in self.said if w.startswith("Fuel ratio too low")]
        self.assertEqual(len(warn), 1)
        three = next(lap for lap, w in self.said if w.startswith("Box in 3 laps. Energy to "))
        self.assertEqual(warn[0][0], three)                                  # with the 3-laps call
        before = next(s for s in reversed(self.states) if s["guide"] and s["guide"]["phase"] == "box")
        take = before["guide"]["take"]
        self.assertEqual(warn[0][1], f"Fuel ratio too low. Set {take['fuel_ratio']:.2f}.")
        after = next(s for s in self.states if s["player"]["lap"] == take["lap"] + 1 and not s["player"]["in_pit"])
        self.assertEqual(after["player"]["ratio_set"], take["fuel_ratio"])
        self.assertEqual(self.sim.energy_target, take["energy_to_pct"])
        # Out of the pits: the tank as filled, less the few hundred metres to the pit exit.
        self.assertAlmostEqual(after["player"]["fuel_l"], take["fuel_after_l"], delta=0.5)
        self.assertAlmostEqual(after["player"]["energy_pct"], take["energy_to_pct"], delta=1.0)

    def test_a_ratio_left_too_low_says_so_only_once_a_stint(self):
        sim, states, said = run_sim(40, lock=True, follow_ratio=False)
        warn = [w for _, w in said if w.startswith("Fuel ratio too low")]
        self.assertEqual(len(warn), 1)                                       # one stop in this race
        self.assertEqual(sim.fuel_ratio, 0.45)

    def test_a_high_ratio_says_how_much_is_carried(self):
        _, states, said = run_sim(5, fuel_ratio=0.60)
        p = states[-1]["player"]
        self.assertEqual(p["ratio_status"], "high")
        self.assertGreaterEqual(p["ratio_extra_l"], 2.0)
        self.assertEqual(p["ratio_advice"], f"About {p['ratio_extra_l']:.0f} L more fuel than needed. "
                                            f"A fuel ratio of {p['ratio_recommended']:.2f} is enough.")
        self.assertFalse([w for _, w in said if "ratio" in w])

    def test_the_right_ratio_is_ok(self):
        _, states, _ = run_sim(5, fuel_ratio=0.49)
        p = states[-1]["player"]
        self.assertEqual((p["ratio_recommended"], p["ratio_status"], p["ratio_advice"]), (0.49, "ok", None))

    def test_a_menu_top_too_low_is_said_as_such(self):
        # The menu's top ratio below what the car needs: not "fills the tank" (it does not).
        import dataclasses
        sim, eng = Simulator(race_minutes=40, seed=3, fuel_ratio=0.40), Engineer(log_dir=None)
        while True:
            sim.step(0.5)
            snap = sim.snapshot()
            state = eng.update(dataclasses.replace(snap, extra=dict(snap.extra, fuel_ratio_max=0.40)))
            if state["player"]["lap"] >= 5:
                break
        p = state["player"]
        self.assertTrue(p["ratio_capped"])
        self.assertEqual(p["ratio_advice"], "Even the top fuel ratio, 0.40, is too low: fuel runs out before energy.")

    def test_cars_without_it_have_nothing(self):
        sim, eng = Simulator(race_minutes=20, seed=3), Engineer(log_dir=None)
        for _ in range(900):
            sim.step(0.5)
            state = eng.update(sim.snapshot())
        p = state["player"]
        self.assertFalse(p["ratio_mode"])
        for key in ("ratio_measured", "ratio_recommended", "ratio_set", "ratio_status", "ratio_advice"):
            self.assertIsNone(p[key], key)
        self.assertTrue(all(s["fuel_ratio"] is None for pl in state["plans"] for s in pl["stops"]))
        # A menu with a fuel item, or no menu at all, is planned as before even with energy.
        self.assertNotIn("fuel_ratio_set", sim.snapshot().extra)


class VoiceTests(unittest.TestCase):
    def test_take_words_for_a_fuel_ratio_car(self):
        take = {"add_l": 46.3, "energy_to_pct": 85, "new_tyres": False, "fuel_ratio": 0.95}
        self.assertEqual(take_words(take), "Energy to 85 percent. Fuel ratio 0.95. Keep These Tyres.")
        self.assertEqual(take_words(dict(take, fuel_ratio=1.0, new_tyres=True)),
                         "Energy to 85 percent. Fuel ratio 1.00. All New Tyres.")
        self.assertEqual(take_words(dict(take, fuel_ratio=None)),
                         "Energy to 85 percent. Fuel, 46 litres. Keep These Tyres.")       # as before
        # With the litres the cockpit will show after the stop, in the game's order.
        self.assertEqual(take_words(dict(take, fuel_after_l=80.8), "Medium"),
                         "Energy to 85 percent. Fuel ratio 0.95. 81 litres. Keep These Tyres.")

    def state(self, lap, until_lap=10, status="low", t=100.0, in_pit=False):
        stop = {"lap": until_lap, "in_laps": 3.0, "add_l": 40.0, "energy_to_pct": 85, "new_tyres": False,
                "est_stop_s": 40, "fuel_ratio": 0.95, "fuel_after_l": 80.8}
        state = {"session": {"elapsed_s": t, "finished": False},
                 "player": {"id": 1, "lap": lap, "in_pit": in_pit, "ratio_status": status, "ratio_recommended": 0.95},
                 "cars": [{"id": 1, "frac": 0.2}],
                 "plans": [{"id": "A", "key": "long", "name": "Run long", "stop_count": 1, "tyre_risk": False,
                            "stops": [stop]}],
                 "call": {"recommended": "A"}, "guide": None, "tyres": None}
        state["next_stop"] = next_stop(state)
        return state

    def speak(self, calls, lap, t0, **kw):
        out = []
        for i in range(8):
            out += calls.update(self.state(lap, t=t0 + i * 0.5, **kw))
        return out

    FILL = "Energy to 85 percent. Fuel ratio 0.95. 81 litres. Keep These Tyres."

    def test_the_low_ratio_warning_comes_once_with_the_countdown(self):
        calls = PitCalls()
        self.assertEqual(self.speak(calls, 5, 100.0), ["Box in 5 laps. " + self.FILL])   # five laps out: no warning yet
        self.assertEqual(self.speak(calls, 7, 200.0), ["Box in 3 laps. " + self.FILL, "Fuel ratio too low. Set 0.95."])
        self.assertEqual(self.speak(calls, 9, 300.0), ["Box next lap. " + self.FILL])     # not again this stint
        # After a stop, the next stint can have its own warning.
        calls.update(self.state(10, t=400.0, in_pit=True))
        self.assertEqual(self.speak(calls, 28, 500.0, until_lap=31),
                         ["Box in 3 laps. " + self.FILL, "Fuel ratio too low. Set 0.95."])

    def test_no_warning_when_the_ratio_is_enough(self):
        for status in ("ok", "high", None):
            self.assertEqual(self.speak(PitCalls(), 7, 100.0, status=status), ["Box in 3 laps. " + self.FILL], status)


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")

    def test_the_pit_screen_shows_energy_and_ratio_instead_of_litres(self):
        start = self.pit.index("function takeText")
        body = self.pit[start:self.pit.index("\n}", start)]
        # "Energy to", as the main page, the voice and the litre cars say it.
        self.assertIn("'Energy to ' + t.energy_to_pct + '% · ratio ' + num(t.fuel_ratio, 2)", body)
        self.assertLess(body.index("t.fuel_ratio != null"), body.index("'Fuel +'"))   # instead of, not as well
        self.assertIn("'Fuel ratio too low: set ' + num(p.ratio_recommended, 2)", self.pit)

    def test_the_main_screen_shows_set_and_needs_and_the_warning(self):
        self.assertIn("'Fuel ratio: ' + bits.join(' · ')", self.main)
        self.assertIn("'set ' + num(p.ratio_set, 2)", self.main)
        self.assertIn("'needs ' + num(p.ratio_recommended, 2)", self.main)
        self.assertIn("w.textContent = p.ratio_advice || ''", self.main)
        self.assertIn("'ratio ' + num(first.fuel_ratio, 2)", self.main)

    def test_every_ratio_field_the_pages_read_is_sent(self):
        _, states, _ = run_sim(3)
        sent = set(states[-1]["player"])
        for page in (self.pit, self.main):
            for key in set(re.findall(r"\bp\.(ratio_[a-z_]+)\b", page)):
                self.assertIn(key, sent)
        stop = states[-1]["plans"][0]["stops"][0]
        for key in ("fuel_ratio", "fuel_after_l"):
            self.assertIn(key, stop)


if __name__ == "__main__":
    unittest.main()
