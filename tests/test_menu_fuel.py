"""The pit menu's fuel in a car without virtual energy (menufuel.py, lmu_source.parse_pit_fuel).

Le Mans Ultimate's cars without virtual energy have a FUEL item in the pit menu whose settings read
"45L/4 laps" (the litres the tank is filled to, and the laps the game says they last); with the
game's relative fuel strategy "+30L/3 laps" (the litres to add); the game may show gallons. The
forms are the ones CrewChief V4's pit-menu parser reads. The app reads the setting (never writes
it) and says when it puts in too little for the next stop: on Main, on the Pit screen, and once a
stint from three laps out, "Pit menu fuel too low. Set 51 litres, 5 laps.".

No game, server or sound: made-up menus, the simulator, and a stand-in for the game's shared memory
and web API.
"""
from __future__ import annotations

import dataclasses
import json
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import lmu_source as lmu
from race_engineer import menufuel
from race_engineer.engineer import Engineer
from race_engineer.pitcalls import PitCalls, next_stop
from race_engineer.simulator import Simulator

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(__file__).resolve().parent / "data"
WEB = ROOT / "race_engineer" / "web"


def fuel_item(texts, current):
    return {"PMC Value": 1, "currentSetting": current, "default": 0, "name": "FUEL:",
            "settings": [{"text": t} for t in texts]}


def litre_texts(top=75, per_lap=10):
    """A car's FUEL settings from 5 L up, as Le Mans Ultimate writes them: "45L/4 laps"."""
    return [f"{n}L/{n // per_lap} laps" for n in range(5, top + 1)]


def menu_at(text, texts=None):
    texts = texts or litre_texts()
    return lmu.parse_pit_fuel([fuel_item(texts, texts.index(text))])


class ParseTests(unittest.TestCase):
    def test_the_forms_crewchief_reads(self):
        cases = {
            "45L/4 laps": {"l": 45.0, "shown": 45.0, "unit": "L", "laps": 4, "add": False},
            "10L/1 laps": {"l": 10.0, "shown": 10.0, "unit": "L", "laps": 1, "add": False},
            "62.0gal/6 laps": {"l": 234.7, "shown": 62.0, "unit": "gal", "laps": 6, "add": False},
            "+30L/3 laps": {"l": 30.0, "shown": 30.0, "unit": "L", "laps": 3, "add": True},
            "+ 1.6/2": {"l": 6.1, "shown": 1.6, "unit": "gal", "laps": 2, "add": True},     # rFactor 2: tenths are gallons
            "62/6 laps": {"l": 62.0, "shown": 62.0, "unit": "L", "laps": 6, "add": False},  # rFactor 2: whole litres
            "+0.0L": {"l": 0.0, "shown": 0.0, "unit": "L", "laps": None, "add": True},
            "+99": {"l": 99.0, "shown": 99.0, "unit": "L", "laps": None, "add": True},
            " 52L / 5 laps ": {"l": 52.0, "shown": 52.0, "unit": "L", "laps": 5, "add": False},
            "3.5Gal/1 lap": {"l": 13.2, "shown": 3.5, "unit": "gal", "laps": 1, "add": False},
        }
        for text, want in cases.items():
            self.assertEqual(lmu.parse_menu_fuel(text), want, text)

    def test_texts_that_are_not_fuel_amounts(self):
        for text in ("N/A", "", "Do Not Repair", "lots", "999L/2 laps", "-5L/0 laps", "45L/four laps", None, 45, ["45L"]):
            self.assertIsNone(lmu.parse_menu_fuel(text), text)

    def test_the_fuel_item_of_a_car_without_virtual_energy(self):
        texts = litre_texts(63)
        menu = [{"name": "DAMAGE:", "currentSetting": 0, "settings": [{"text": "N/A"}]},
                {"name": "DRIVER:", "currentSetting": 0, "settings": [{"text": "A Driver"}]},
                fuel_item(texts, 40), {"name": "TIRES:", "currentSetting": 0, "settings": [{"text": "No Change"}]}]
        got = lmu.parse_pit_fuel(menu)
        self.assertEqual({k: v for k, v in got.items() if k != "steps"},
                         {"set_l": 45.0, "text": "45L/4 laps", "shown": 45.0, "unit": "L", "laps": 4, "add": False,
                          "top_l": 63.0})
        self.assertEqual(len(got["steps"]), len(texts))
        self.assertEqual(got["steps"][:2], [[5.0, 5.0, 0], [6.0, 6.0, 0]])
        self.assertEqual(got["steps"][-1], [63.0, 63.0, 6])
        json.dumps(got)                                         # it travels in the snapshot and the logs

    def test_the_value_is_read_from_the_setting_text_not_worked_out_from_the_index(self):
        got = lmu.parse_pit_fuel([fuel_item(["60L/6 laps", "20L/2 laps", "40L/4 laps"], 1)])
        self.assertEqual((got["set_l"], got["text"], got["top_l"]), (20.0, "20L/2 laps", 60.0))

    def test_gallons_and_the_relative_strategy(self):
        got = lmu.parse_pit_fuel([fuel_item(["10.0gal/3 laps", "12.5gal/4 laps", "15.0gal/5 laps"], 1)])
        self.assertEqual((got["set_l"], got["shown"], got["unit"], got["laps"], got["add"]), (47.3, 12.5, "gal", 4, False))
        self.assertEqual(got["steps"][-1], [56.8, 15.0, 5])
        got = lmu.parse_pit_fuel([fuel_item(["+0L/0 laps", "+10L/1 laps", "+20L/2 laps"], 2)])
        self.assertEqual((got["set_l"], got["add"], got["top_l"]), (20.0, True, 20.0))

    def test_settings_of_another_kind_are_not_steps(self):
        got = lmu.parse_pit_fuel([fuel_item(["N/A", "45L/4 laps", "+5L/0 laps", "50.0gal/9 laps", "50L/5 laps"], 1)])
        self.assertEqual(got["steps"], [[45.0, 45.0, 4], [50.0, 50.0, 5]])

    def test_the_menu_nested_in_the_repair_and_refuel_screen(self):
        nested = {"pitMenu": {"pitMenu": [fuel_item(["30L/3 laps", "31L/3 laps"], 1)]}, "fuelInfo": {}}
        self.assertEqual(lmu.parse_pit_fuel(nested)["set_l"], 31.0)

    def test_a_car_with_virtual_energy_and_no_fuel_item_has_none(self):
        gt3 = json.loads((DATA / "lmu_pit_menu_gt3.json").read_text(encoding="utf-8-sig"))
        self.assertIsNone(lmu.parse_pit_fuel(gt3))

    def test_missing_or_broken_items_are_tolerated(self):
        for current in (5, -1, None, "1", True):
            got = lmu.parse_pit_fuel([fuel_item(["30L/3 laps", "31L/3 laps"], current)])
            self.assertIsNone(got["set_l"], current)
            self.assertEqual(got["steps"], [[30.0, 30.0, 3], [31.0, 31.0, 3]])
        got = lmu.parse_pit_fuel([fuel_item(["N/A"], 0)])
        self.assertEqual((got["set_l"], got["text"], got["steps"], got["top_l"]), (None, "N/A", [], None))
        for nonsense in (None, {}, [], "menu", {"pitMenu": "x"}, [1, 2, 3], [{"no": "name"}],
                         [{"name": "FUEL:", "currentSetting": 0, "settings": "45L"}]):
            got = lmu.parse_pit_fuel(nonsense)
            self.assertTrue(got is None or got["set_l"] is None, nonsense)

    def test_read_with_the_pit_menu_by_get_only(self):
        paths = {key: path for key, path, *_ in lmu._WebApi.FETCHES}
        self.assertEqual(paths["pit_fuel"], paths["pit_menu"])            # one GET serves both
        self.assertIs(next(p for k, _, p, *_ in lmu._WebApi.FETCHES if k == "pit_fuel"), lmu.parse_pit_fuel)


class StateTests(unittest.TestCase):
    """menufuel.menu_fuel_state on made-up figures: 20 L in the tank, 3 L a lap, 3 laps to the stop
    (11 L on arrival), and a stop that puts in 40 L, so the menu should read 51 L."""

    def state(self, text, add_l=40.0, texts=None, **kw):
        args = dict(fuel_l=20.0, fuel_per_lap=3.0, capacity_l=75.0, to_stop_laps=3.0, has_energy=False)
        args.update(kw)
        take = kw.pop("take", None) or {"lap": 12, "add_l": add_l, "new_tyres": False}
        args.pop("take", None)
        return menufuel.menu_fuel_state(menu_at(text, texts), take, **args)

    def test_too_little_says_the_setting_to_make(self):
        s = self.state("45L/4 laps")
        self.assertEqual((s["menu_fuel_mode"], s["menu_fuel_set"], s["menu_fuel_set_l"], s["menu_fuel_add"]),
                         (True, "45L/4 laps", 45.0, False))
        self.assertEqual((s["menu_fuel_need_l"], s["menu_fuel_rec"], s["menu_fuel_rec_l"], s["menu_fuel_rec_laps"]),
                         (51.0, "51L/5 laps", 51.0, 5))
        self.assertEqual((s["menu_fuel_status"], s["menu_fuel_short_l"], s["menu_fuel_capped"]), ("low", 6.0, False))
        self.assertEqual(s["menu_fuel_advice"], "The pit menu puts in 6 L too little. Set 51L/5 laps.")
        self.assertEqual(menufuel.words(s), "Pit menu fuel too low. Set 51 litres, 5 laps.")
        # One step under is still too little.
        s = self.state("50L/5 laps")
        self.assertEqual((s["menu_fuel_status"], s["menu_fuel_short_l"], s["menu_fuel_rec"]), ("low", 1.0, "51L/5 laps"))
        self.assertEqual(s["menu_fuel_advice"], "The pit menu puts in 1 L too little. Set 51L/5 laps.")

    def test_the_right_setting_is_ok(self):
        for text in ("51L/5 laps", "52L/5 laps"):
            s = self.state(text)
            self.assertEqual((s["menu_fuel_status"], s["menu_fuel_advice"]), ("ok", None), text)
            self.assertIsNone(menufuel.words(s))
        # A quarter of a litre under what the stop needs is near enough: the step below is the one to set.
        s = self.state("51L/5 laps", add_l=40.2)
        self.assertEqual((s["menu_fuel_rec"], s["menu_fuel_status"]), ("51L/5 laps", "ok"))
        self.assertEqual(self.state("51L/5 laps", add_l=40.4)["menu_fuel_rec"], "52L/5 laps")

    def test_too_much_says_how_much_is_carried(self):
        s = self.state("60L/6 laps")
        self.assertEqual((s["menu_fuel_status"], s["menu_fuel_extra_l"]), ("high", 9.0))
        self.assertEqual(s["menu_fuel_advice"], "About 9 L more fuel than needed. 51L/5 laps is enough.")
        self.assertIsNone(menufuel.words(s))                     # shown, never said

    def test_the_relative_strategy_sets_the_litres_to_add(self):
        texts = [f"+{n}L/{n // 10} laps" for n in range(0, 71)]
        s = self.state("+30L/3 laps", texts=texts)
        self.assertEqual((s["menu_fuel_add"], s["menu_fuel_need_l"], s["menu_fuel_rec"], s["menu_fuel_status"]),
                         (True, 40.0, "+40L/4 laps", "low"))
        self.assertEqual(s["menu_fuel_short_l"], 10.0)
        self.assertEqual(menufuel.words(s), "Pit menu fuel too low. Set plus 40 litres, 4 laps.")
        self.assertEqual(self.state("+40L/4 laps", texts=texts)["menu_fuel_status"], "ok")

    def test_gallons_are_said_in_gallons(self):
        texts = [f"{n / 10:.1f}gal/{n // 30} laps" for n in range(10, 200)]
        s = self.state("12.0gal/4 laps", texts=texts)              # 45.4 L
        self.assertEqual((s["menu_fuel_unit"], s["menu_fuel_rec"], s["menu_fuel_status"]), ("gal", "13.5gal/4 laps", "low"))
        self.assertEqual(menufuel.words(s), "Pit menu fuel too low. Set 13.5 gallons, 4 laps.")

    def test_the_menu_top_too_low(self):
        texts = litre_texts(45)
        s = self.state("40L/4 laps", texts=texts)
        self.assertEqual((s["menu_fuel_rec"], s["menu_fuel_capped"], s["menu_fuel_status"]), ("45L/4 laps", True, "low"))
        self.assertEqual(s["menu_fuel_advice"], "The pit menu puts in 11 L too little. Set the top, 45L/4 laps (still 6 L short).")
        s = self.state("45L/4 laps", texts=texts)
        self.assertEqual((s["menu_fuel_status"], s["menu_fuel_advice"]),
                         ("ok", "Even the top of the pit menu, 45L/4 laps, is 6 L short."))
        self.assertIsNone(menufuel.words(s))

    def test_a_full_tank_stop_needs_the_tank(self):
        s = self.state("60L/6 laps", take={"lap": 12, "add_l": 64.0, "full_tank": True})
        self.assertEqual((s["menu_fuel_need_l"], s["menu_fuel_rec"], s["menu_fuel_status"]), (75.0, "75L/7 laps", "low"))
        self.assertEqual(self.state("75L/7 laps", take={"lap": 12, "add_l": 64.0, "full_tank": True})["menu_fuel_status"], "ok")
        # The tank, whatever litres the stop was given (11 L on arrival: 64 L of room, not 50).
        s = self.state("62L/6 laps", take={"lap": 12, "add_l": 50.0, "full_tank": True})
        self.assertEqual((s["menu_fuel_need_l"], s["menu_fuel_rec"], s["menu_fuel_status"]), (75.0, "75L/7 laps", "low"))
        self.assertEqual(s["menu_fuel_short_l"], 13.0)

    def test_a_stop_with_no_fuel(self):
        s = self.state("10L/1 laps", add_l=0.0)                  # 11 L on arrival: filled to 10, nothing goes in
        self.assertEqual((s["menu_fuel_status"], s["menu_fuel_rec"], s["menu_fuel_need_l"]), ("ok", None, None))
        s = self.state("30L/3 laps", add_l=0.0)
        self.assertEqual((s["menu_fuel_status"], s["menu_fuel_extra_l"]), ("high", 19.0))
        self.assertEqual(s["menu_fuel_advice"], "The pit menu puts in about 19 L, and this stop needs no fuel.")
        # Already the lowest setting the menu offers: nothing lower to set, so never "high".
        texts = [f"{n}L/{n // 10} laps" for n in range(20, 76)]
        s = self.state("20L/2 laps", add_l=0.0, texts=texts)
        self.assertEqual((s["menu_fuel_status"], s["menu_fuel_extra_l"], s["menu_fuel_advice"]), ("ok", None, None))
        self.assertEqual(self.state("30L/3 laps", add_l=0.0, texts=texts)["menu_fuel_status"], "high")

    def test_a_menu_in_part_litres_is_written_as_it_shows_them(self):
        texts = [f"{n / 2:.1f}L/{int(n / 2) // 10} laps" for n in range(10, 151)]     # 5.0L .. 75.0L in halves
        s = self.state("45.0L/4 laps", texts=texts, add_l=40.4)                          # needs 51.4 L
        self.assertEqual((s["menu_fuel_rec"], s["menu_fuel_rec_l"], s["menu_fuel_status"]), ("51.5L/5 laps", 51.5, "low"))
        self.assertEqual(menufuel.words(s), "Pit menu fuel too low. Set 51.5 litres, 5 laps.")
        self.assertEqual(menufuel.setting_text(51.0, "L", 5, False), "51L/5 laps")

    def test_the_settings_not_known(self):
        menu = dict(menu_at("45L/4 laps"), steps=[])
        s = menufuel.menu_fuel_state(menu, {"lap": 12, "add_l": 40.3}, fuel_l=20.0, fuel_per_lap=3.0, capacity_l=75.0,
                                     to_stop_laps=3.0, has_energy=False)
        self.assertEqual((s["menu_fuel_rec"], s["menu_fuel_rec_laps"], s["menu_fuel_status"]), ("52L", None, "low"))
        self.assertEqual(menufuel.words(s), "Pit menu fuel too low. Set 52 litres.")

    def test_only_the_setting_when_there_is_nothing_to_check(self):
        for kw in ({"checked": False}, {"fuel_per_lap": None}, {"to_stop_laps": None}, {"fuel_l": None},
                   {"take": {"fuel_unknown": True, "add_l": 0.0}}):
            s = self.state("45L/4 laps", **kw)
            self.assertEqual((s["menu_fuel_mode"], s["menu_fuel_set"]), (True, "45L/4 laps"), kw)
            for key in ("menu_fuel_need_l", "menu_fuel_rec", "menu_fuel_status", "menu_fuel_advice"):
                self.assertIsNone(s[key], (kw, key))
        s = menufuel.menu_fuel_state(menu_at("45L/4 laps"), None, fuel_l=20.0, fuel_per_lap=3.0, capacity_l=75.0,
                                     to_stop_laps=3.0, has_energy=False)
        self.assertEqual((s["menu_fuel_mode"], s["menu_fuel_status"]), (True, None))

    def test_cars_with_virtual_energy_or_no_fuel_item_have_nothing(self):
        for menu, energy in ((menu_at("45L/4 laps"), True), (None, False), ({}, False), ({"set_l": None}, False),
                             ("45L", False)):
            s = menufuel.menu_fuel_state(menu, {"lap": 12, "add_l": 40.0}, fuel_l=20.0, fuel_per_lap=3.0,
                                         capacity_l=75.0, to_stop_laps=3.0, has_energy=energy)
            self.assertEqual(set(s), set(menufuel.FIELDS))
            self.assertFalse(s["menu_fuel_mode"])
            self.assertTrue(all(s[k] is None for k in menufuel.FIELDS if k != "menu_fuel_mode"), menu)

    def test_laps_to_the_stop(self):
        self.assertEqual(menufuel.laps_to_stop(12, 10, 0.25), 2.75)     # the rest of lap 10, then 11 and 12
        self.assertEqual(menufuel.laps_to_stop(10, 10, 0.5), 0.5)
        self.assertEqual(menufuel.laps_to_stop(9, 10, 0.5), 0.0)
        self.assertIsNone(menufuel.laps_to_stop(None, 10, 0.5))

    def test_the_setting_as_the_menu_writes_it(self):
        self.assertEqual(menufuel.setting_text(52.0, "L", 5, False), "52L/5 laps")
        self.assertEqual(menufuel.setting_text(30.0, "L", 3, True), "+30L/3 laps")
        self.assertEqual(menufuel.setting_text(13.8, "gal", None, False), "13.8gal")

    def test_one_lap_and_one_litre_are_said_singular(self):
        s = {"menu_fuel_status": "low", "menu_fuel_rec_shown": 1.0, "menu_fuel_unit": "L", "menu_fuel_rec_laps": 1}
        self.assertEqual(menufuel.words(s), "Pit menu fuel too low. Set 1 litre, 1 lap.")
        self.assertEqual(menufuel.words(dict(s, menu_fuel_rec_laps=0)), "Pit menu fuel too low. Set 1 litre.")


class VoiceTests(unittest.TestCase):
    def state(self, lap, until_lap=10, status="low", t=100.0, in_pit=False):
        stop = {"lap": until_lap, "in_laps": 3.0, "add_l": 40.0, "new_tyres": False, "est_stop_s": 40}
        player = {"id": 1, "lap": lap, "in_pit": in_pit, "menu_fuel_status": status, "menu_fuel_rec_shown": 51.0,
                  "menu_fuel_unit": "L", "menu_fuel_rec_laps": 5, "menu_fuel_add": False}
        state = {"session": {"elapsed_s": t, "finished": False}, "player": player,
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

    FILL = "Fuel, 40 litres. Keep These Tyres."
    WARN = "Pit menu fuel too low. Set 51 litres, 5 laps."

    def test_the_warning_comes_once_with_the_countdown(self):
        calls = PitCalls()
        self.assertEqual(self.speak(calls, 5, 100.0), ["Box in 5 laps. " + self.FILL])      # five laps out: not yet
        self.assertEqual(self.speak(calls, 7, 200.0), ["Box in 3 laps. " + self.FILL, self.WARN])
        self.assertEqual(self.speak(calls, 9, 300.0), ["Box next lap. " + self.FILL])        # not again this stint
        calls.update(self.state(10, t=400.0, in_pit=True))                                   # the stop: the next stint has its own
        self.assertEqual(self.speak(calls, 28, 500.0, until_lap=31), ["Box in 3 laps. " + self.FILL, self.WARN])

    def test_no_warning_when_the_setting_is_enough(self):
        for status in ("ok", "high", None):
            self.assertEqual(self.speak(PitCalls(), 7, 100.0, status=status), ["Box in 3 laps. " + self.FILL], status)


def run_lmp2(text, laps=None, minutes=55, lock=True, texts=None, grid=(("LMP2", 5), ("LMGT3", 8))):
    """A simulated race in an LMP2 (no virtual energy: litres only), its pit menu's FUEL item set to
    `text` all race as the game's web API would read it; up to the lap after the first stop, or `laps`."""
    menu = menu_at(text, texts)
    sim = Simulator(race_minutes=minutes, seed=3, grid=list(grid))
    eng, calls = Engineer(log_dir=None), PitCalls()
    said, states, locked, stopped = [], [], False, None
    while True:
        sim.step(0.5)
        snap = sim.snapshot()
        state = eng.update(dataclasses.replace(snap, extra=dict(snap.extra, pit_menu_fuel=menu)))
        sim.follow(eng.orders)
        if lock and not locked and state["plans"] and state["player"]["burn_laps"] >= 2:
            eng.select_plan("A")
            locked = True
        said += [(state["player"]["lap"], w) for w in calls.update(state)]
        states.append(state)
        p = state["player"]
        if p["in_pit"] and stopped is None:
            stopped = p["lap"]
        if state["session"]["finished"] or (laps is not None and p["lap"] >= laps) or \
                (stopped is not None and p["lap"] > stopped + 1):
            return sim, states, said


class EngineerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim, cls.states, cls.said = run_lmp2("20L/2 laps")

    def test_the_setting_is_checked_against_the_stop(self):
        s = next(s for s in self.states if s["player"]["lap"] == 10)
        p, ns = s["player"], s["next_stop"]
        self.assertIsNone(p["energy_pct"])
        self.assertFalse(p["ratio_mode"])
        self.assertEqual((p["menu_fuel_mode"], p["menu_fuel_set"], p["menu_fuel_set_l"]), (True, "20L/2 laps", 20.0))
        self.assertIsNotNone(ns["take"])
        # The tank after the stop: what is there on arrival at this burn, plus what the stop puts in.
        me = next(c for c in s["cars"] if c["id"] == p["id"])
        arrive = p["fuel_l"] - p["fuel_per_lap"] * menufuel.laps_to_stop(ns["lap"], p["lap"], me["frac"])
        self.assertAlmostEqual(p["menu_fuel_need_l"], arrive + ns["take"]["add_l"], delta=0.2)
        self.assertEqual(p["menu_fuel_status"], "low")
        self.assertGreaterEqual(p["menu_fuel_rec_l"], p["menu_fuel_need_l"] - menufuel.NEAR_L)
        self.assertEqual(p["menu_fuel_rec"], f"{p['menu_fuel_rec_l']:.0f}L/{int(p['menu_fuel_rec_l']) // 10} laps")
        self.assertRegex(p["menu_fuel_advice"], r"^The pit menu puts in \d+ L too little\. Set \d+L/\d+ laps\.$")

    def test_said_once_with_the_three_laps_call(self):
        warn = [(lap, w) for lap, w in self.said if w.startswith("Pit menu fuel too low")]
        self.assertEqual(len(warn), 1)
        three = next(lap for lap, w in self.said if w.startswith("Box in 3 laps. Fuel, "))
        self.assertEqual(warn[0][0], three)
        self.assertRegex(warn[0][1], r"^Pit menu fuel too low\. Set \d+ litres, \d+ laps\.$")
        at = next(s for s in self.states if s["player"]["lap"] == three)["player"]
        self.assertEqual(warn[0][1], menufuel.words(at))
        self.assertFalse([w for _, w in self.said if "ratio" in w.lower()])

    def test_nothing_checked_in_the_pits(self):
        pit = [s["player"] for s in self.states if s["player"]["in_pit"]]
        self.assertTrue(pit)
        self.assertTrue(all(p["menu_fuel_mode"] and p["menu_fuel_status"] is None for p in pit))

    def test_the_right_setting_is_not_said(self):
        s = next(s for s in self.states if s["player"]["lap"] == 10)
        right = f"{s['player']['menu_fuel_rec_l']:.0f}L/{int(s['player']['menu_fuel_rec_l']) // 10} laps"
        _, states, said = run_lmp2(right)
        self.assertEqual(next(s for s in states if s["player"]["lap"] == 10)["player"]["menu_fuel_status"], "ok")
        self.assertTrue([w for _, w in said if w.startswith("Box in 3 laps. Fuel, ")])
        self.assertFalse([w for _, w in said if w.startswith("Pit menu fuel")])

    def test_a_car_with_virtual_energy_is_left_to_the_fuel_ratio(self):
        sim, eng = Simulator(race_minutes=20, seed=3), Engineer(log_dir=None)
        menu = menu_at("45L/4 laps")
        for _ in range(400):
            sim.step(0.5)
            snap = sim.snapshot()
            state = eng.update(dataclasses.replace(snap, extra=dict(snap.extra, pit_menu_fuel=menu)))
        p = state["player"]
        self.assertIsNotNone(p["energy_pct"])
        self.assertFalse(p["menu_fuel_mode"])
        self.assertTrue(all(p[k] is None for k in menufuel.FIELDS if k != "menu_fuel_mode"))

    def test_no_menu_read_changes_nothing(self):
        sim, eng = Simulator(race_minutes=20, seed=3, grid=[("LMP2", 5), ("LMGT3", 8)]), Engineer(log_dir=None)
        for _ in range(400):
            sim.step(0.5)
            state = eng.update(sim.snapshot())
        self.assertNotIn("pit_menu_fuel", sim.snapshot().extra)
        self.assertFalse(state["player"]["menu_fuel_mode"])


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")

    def test_main_shows_the_setting_what_is_needed_and_the_warning(self):
        self.assertIn('id="f-mfuel"', self.main)
        self.assertIn("'Pit menu fuel: ' + bits.join(' · ')", self.main)
        self.assertIn("'set ' + p.menu_fuel_set", self.main)
        self.assertIn("'needs ' + p.menu_fuel_rec", self.main)
        self.assertIn("w.textContent = p.menu_fuel_advice || ''", self.main)
        self.assertIn("p.menu_fuel_status === 'low' ? ' low' : ''", self.main)

    def test_the_pit_screen_warns_when_it_is_low(self):
        self.assertIn("'Pit menu fuel too low: set ' + p.menu_fuel_rec", self.pit)
        self.assertIn("p.menu_fuel_status === 'low'", self.pit)

    def test_every_field_the_pages_read_is_sent(self):
        _, states, _ = run_lmp2("20L/2 laps", laps=3, lock=False)
        sent = set(states[-1]["player"])
        for page in (self.pit, self.main):
            for key in set(re.findall(r"\bp\.(menu_fuel_[a-z_]+)\b", page)):
                self.assertIn(key, sent)
        self.assertTrue(set(menufuel.FIELDS) <= sent)

    def test_the_docs_say_it_and_credit_crewchief(self):
        lmu_doc = (ROOT / "docs" / "LE-MANS-ULTIMATE.md").read_text(encoding="utf-8")
        self.assertIn("pit_menu_fuel", lmu_doc)
        section = lmu_doc[lmu_doc.index("### The fuel item"):]
        section = section[:section.index("\n### ", 5)]
        self.assertIn("CrewChief V4", section)
        self.assertIn("MIT licence", section)
        for name in ("docs/API.md", "docs/DEVELOPMENT.md"):
            self.assertIn("menu_fuel_status", (ROOT / name).read_text(encoding="utf-8"), name)
        for name in ("README.md", "docs/USER-MANUAL.md", "docs/STRATEGY.md"):
            self.assertIn("Pit menu fuel too low. Set 51 litres, 5 laps.", (ROOT / name).read_text(encoding="utf-8"), name)


@unittest.skipUnless(sys.platform == "win32", "the game and its shared memory are Windows only")
class SourceTests(unittest.TestCase):
    """The FUEL item through the Le Mans Ultimate reader, from a stand-in for its web API."""

    def test_the_setting_reaches_the_engineer_by_get_only(self):
        try:
            from test_lmu_source import WEB_API_PAGES, FakeGame, FakeWebApi
        except ImportError:                              # run from the project folder
            from tests.test_lmu_source import WEB_API_PAGES, FakeGame, FakeWebApi
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        game = FakeGame(f"RaceEngineerMenuFuel_{id(self)}")
        self.addCleanup(game.close)
        me, tele = game.add_car(7, b"Test Driver", b"Test Team 2025 #22", b"LMP2", 2, player=True)
        tele.mFuel, tele.mFuelCapacity, tele.mVirtualEnergy = 40.0, 75.0, 0.0        # no virtual energy
        game.place_car(me, 600.0, 3)
        texts = litre_texts()
        pages = dict(WEB_API_PAGES, **{"/rest/garage/PitMenu/receivePitMenu": [
            {"name": "DAMAGE:", "currentSetting": 0, "settings": [{"text": "N/A"}]}, fuel_item(texts, texts.index("45L/4 laps"))]})
        api = FakeWebApi(pages)
        self.addCleanup(api.close)
        src = lmu.LmuSource(cache_dir=tmp.name, map_name=game.name, web_api_port=api.port)
        self.addCleanup(src.close)
        game.publish(500.0)
        self.assertIsNone(src.poll().extra["pit_menu_fuel"])                        # not read yet
        deadline = time.monotonic() + 10.0
        while "pit_fuel" not in src._api.values() and time.monotonic() < deadline:
            time.sleep(0.05)
        s = src.poll()
        self.assertEqual((s.extra["pit_menu_fuel"]["set_l"], s.extra["pit_menu_fuel"]["text"]), (45.0, "45L/4 laps"))
        self.assertIs(s.extra["pit_menu_fuel_item"], True)
        self.assertIsNone(s.energy_pct)
        state = Engineer(log_dir=None).update(s)
        self.assertEqual((state["player"]["menu_fuel_mode"], state["player"]["menu_fuel_set"]), (True, "45L/4 laps"))
        self.assertEqual(api.methods, {"GET"})                                        # it only ever reads


if __name__ == "__main__":
    unittest.main()
