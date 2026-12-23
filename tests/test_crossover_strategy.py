"""The lap-time crossover in the strategy: plans with a change of tyre kind, wear per condition,
the spoken calls, the pages, Claude's summary, and whole simulated races (rain starting, rain
stopping, and a dry race that must come out as it always did)."""
from __future__ import annotations

import dataclasses
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import strategist
from race_engineer.engineer import Engineer
from race_engineer.pitcalls import PitCalls, cross_evidence_words, next_stop, take_words
from race_engineer.plans import build_plans, follow_plan, laps_after_change
from race_engineer.simulator import Simulator
from race_engineer.tyres import TyreTracker

WEB = Path(__file__).resolve().parent.parent / "race_engineer" / "web"

# Lap 10 of a race with 30 laps to go; the fuel lasts 20 more: one stop, on lap 29.
RACE = dict(current_lap=10, lap_frac=0.5, laps_to_finish=30.0, fuel_l=60.0, fuel_per_lap=3.0, capacity_l=90.0,
            tyre_tread=80.0, tyre_rate=1.0)
WETS = {"to": "wet", "name": "Wet", "gain_s_per_lap": 3.0, "horizon_laps": 30.0, "sets_left": None,
        "tyre_rate": 2.5, "box": False}


def by_key(plans):
    return {p["key"]: p for p in plans}


class PlanChangeTests(unittest.TestCase):
    def test_no_change_is_as_it_always_was(self):
        plans = build_plans(**RACE)
        self.assertEqual(plans, build_plans(**RACE, change=None))
        self.assertEqual(plans, build_plans(**RACE, change={"to": None}))
        for p in plans:
            self.assertEqual((p["compound_cost_s"], p["change_to"]), (0.0, None))
            self.assertNotIn("change_blocked", p)
            for s in p["stops"]:
                self.assertEqual((s["compound"], s["compound_name"], s["compound_change"]), (None, None, False))

    def test_the_change_is_made_at_the_first_stop_with_new_tyres(self):
        before = by_key(build_plans(**RACE))
        plans = by_key(build_plans(**RACE, change=WETS))
        long = plans["long"]
        first, *rest = long["stops"]
        self.assertEqual(first["lap"], before["long"]["stops"][0]["lap"])        # the same stop, ...
        self.assertTrue(first["new_tyres"])                                       # ... new tyres though the tread would do
        self.assertFalse(before["long"]["stops"][0]["new_tyres"])
        self.assertEqual((first["compound"], first["compound_name"], first["compound_change"]), ("wet", "Wet", True))
        for s in rest:
            self.assertEqual((s["compound"], s["compound_change"]), ("wet", False))
        self.assertEqual(long["change_to"], "wet")
        self.assertFalse(long["change_blocked"])
        # Each lap run on slicks to that stop costs the gain: 3 s a lap x the laps to it.
        self.assertAlmostEqual(long["compound_cost_s"], 3.0 * first["in_laps"], delta=0.2)
        self.assertGreater(long["est_time_cost_s"], before["long"]["est_time_cost_s"] + long["compound_cost_s"] - 0.5)

    def test_the_cost_of_the_wrong_tyres_makes_stopping_now_the_cheaper_plan(self):
        plans = by_key(build_plans(**RACE, change=dict(WETS, gain_s_per_lap=8.0)))
        self.assertLess(plans["now"]["compound_cost_s"], 8.0)                     # half a lap on slicks
        self.assertGreater(plans["long"]["compound_cost_s"], 100.0)
        self.assertLess(plans["now"]["est_time_cost_s"], plans["long"]["est_time_cost_s"])
        self.assertTrue(plans["now"]["stops"][0]["compound_change"])
        # Only the laps up to the horizon count (no forecast: a drying track, say, only a few).
        short = by_key(build_plans(**RACE, change=dict(WETS, gain_s_per_lap=8.0, horizon_laps=5.0)))
        self.assertAlmostEqual(short["long"]["compound_cost_s"], 40.0, places=1)

    def test_wear_after_the_change_is_the_new_kinds(self):
        dry = by_key(build_plans(**RACE, change=dict(WETS, tyre_rate=None)))["long"]
        wet = by_key(build_plans(**RACE, change=WETS))["long"]
        laps_after = RACE["laps_to_finish"] - wet["stops"][0]["in_laps"]
        self.assertAlmostEqual(wet["end_tread_pct"], 100.0 - laps_after * 2.5, delta=0.2)
        self.assertAlmostEqual(dry["end_tread_pct"], 100.0 - laps_after * 1.0, delta=0.2)

    def test_no_new_set_of_that_kind_left_changes_nothing(self):
        blocked = build_plans(**RACE, change=dict(WETS, sets_left=0))
        plain = build_plans(**RACE)
        for p, q in zip(blocked, plain):
            self.assertTrue(p.pop("change_blocked"))
            self.assertEqual(p, q)

    def test_the_change_needs_tyres_even_without_tread_figures(self):
        race = {k: v for k, v in RACE.items() if k not in ("tyre_tread", "tyre_rate")}
        first = by_key(build_plans(**race, change=WETS))["long"]["stops"][0]
        self.assertTrue(first["new_tyres"])
        self.assertTrue(first["compound_change"])
        self.assertIsNone(by_key(build_plans(**race))["long"]["stops"][0]["new_tyres"])

    def test_box_offers_a_stop_this_lap_even_when_the_fuel_lasts(self):
        race = dict(RACE, fuel_l=90.0, laps_to_finish=20.0)
        self.assertEqual([p["key"] for p in build_plans(**race)], ["long"])          # no stop needed
        plans = build_plans(**race, change=dict(WETS, box=True))
        self.assertEqual([p["key"] for p in plans], ["long", "now"])
        now = plans[1]["stops"][0]
        self.assertEqual((now["lap"], now["new_tyres"], now["compound"], now["compound_change"]), (10, True, "wet", True))
        self.assertEqual([p["key"] for p in build_plans(**race, change=WETS)], ["long"])   # not without box

    def test_follow_plan_takes_the_change_too(self):
        p = follow_plan(stop_lap=10, fresh_tyres=True, **RACE, change=WETS)
        self.assertTrue(p["stops"][0]["compound_change"])

    def test_laps_after_a_change_fit_the_new_kinds_pace(self):
        # Half a lap then 30 whole laps to go; one stop, at the end of lap 29, leaves 11 laps. On slicks
        # 8 % quicker than the laps the race is forecast on, the 10.75 laps of time (the clock taken
        # to run out three-quarters of the way round the last) are 11.6 laps: 12 begin in it.
        race = dict(RACE, laps_to_finish=30.5)
        slicks = {"to": "dry", "name": "Medium", "gain_s_per_lap": 0.0, "horizon_laps": None, "sets_left": None,
                  "tyre_rate": None, "box": False}
        same = by_key(build_plans(**race, change=slicks))["long"]
        quick = by_key(build_plans(**race, change=dict(slicks, laps_factor=1.08)))["long"]
        a, b = same["stops"][0], quick["stops"][0]
        # Up to the change nothing moves: the same stop, the same laps to it, on the old kind.
        self.assertEqual((a["lap"], a["in_laps"], a["compound_change"]), (29, 19.5, True))
        self.assertEqual((b["lap"], b["in_laps"], b["compound_change"]), (29, 19.5, True))
        # The stop takes a lap more: 12 laps + the 0.5 margin + the 1-lap finish margin at 3 L a lap,
        # less the 1.5 L left (11 laps before).
        self.assertEqual((a["add_l"], b["add_l"]), (36.0, 39.0))
        self.assertEqual((same["end_tread_pct"], quick["end_tread_pct"]), (89.0, 88.0))
        # Its burn too: 3.3 L a lap on the new kind (12 x 3.3 + 1.5 x 3.3 - 1.5).
        thirsty = by_key(build_plans(**race, change=dict(slicks, laps_factor=1.08, fuel_per_lap=3.3)))["long"]
        self.assertEqual(thirsty["stops"][0]["add_l"], 43.0)
        # Energy: 4 % a lap on the new kind against 3.5 % now: (12 + 1.5) x 4 = 54 %.
        e = dict(race, energy_pct=70.0, energy_per_lap=3.5)
        self.assertEqual(by_key(build_plans(**e, change=slicks))["long"]["stops"][0]["energy_to_pct"], 44)
        self.assertEqual(by_key(build_plans(**e, change=dict(slicks, laps_factor=1.08, energy_per_lap=4.0)))
                         ["long"]["stops"][0]["energy_to_pct"], 54)
        # A race of so many laps (no factor), or new tyres no quicker: the laps as they were.
        for factor in (None, 1.0, 0.9):
            self.assertEqual(build_plans(**race, change=dict(slicks, laps_factor=factor)),
                             build_plans(**race, change=slicks))

    def test_a_lap_limit_caps_the_laps_after_a_change(self):
        # As above (12 laps after the stop on slicks), with a lap limit as well as the clock: no more
        # laps after the change than the limit leaves, and never fewer than the forecast's 11.
        race = dict(RACE, laps_to_finish=30.5)
        slicks = {"to": "dry", "name": "Medium", "gain_s_per_lap": 0.0, "horizon_laps": None, "sets_left": None,
                  "tyre_rate": None, "box": False, "laps_factor": 1.08}
        for laps_max, add in ((None, 39.0), (40.0, 39.0), (31.5, 39.0), (30.5, 36.0), (20.0, 36.0)):
            with self.subTest(laps_max=laps_max):
                long = by_key(build_plans(**race, change=dict(slicks, laps_max=laps_max)))["long"]
                self.assertEqual(long["stops"][0]["add_l"], add)

    def test_team_driver_times_after_a_change_add_up_to_the_time_left(self):
        # 16 laps of 110 s left, the stop for slicks 7 % quicker than now: more laps after it, but
        # quicker ones, so the drivers are not credited with time the race does not have (before,
        # the laps after it were timed at the wets' 110 s: driver B 1670 s against 1518 s).
        from race_engineer.team import Crew
        lap, left = 110.0, 16 * 110.0
        race = dict(current_lap=20, lap_frac=0.0, laps_to_finish=16.0, fuel_l=20.0, fuel_per_lap=3.0,
                    capacity_l=90.0, energy_pct=25.0, energy_per_lap=7.0, tyre_tread=60.0, tyre_rate=1.0)
        crew = Crew(names=("A", "B"), current=0, driven_s=(1900.0, 0.0), block_s=1900.0, lap_s=lap,
                    max_stint_s=None, min_drive_s=1500.0)
        slicks = {"to": "dry", "name": "Medium", "gain_s_per_lap": 5.0, "horizon_laps": None, "sets_left": None,
                  "tyre_rate": None, "box": True}
        for factor in (None, 1.07):
            plans = build_plans(**race, crew=crew, change=dict(slicks, laps_factor=factor))
            self.assertTrue(plans)
            for p in plans:
                with self.subTest(factor=factor, plan=p["key"]):
                    self.assertTrue(p["drivers"])
                    stopped = sum(s["est_stop_s"] - (s["swap_extra_s"] or 0.0) for s in p["stops"])
                    driving = sum(r["planned_s"] - r["driven_s"] for r in p["drivers"]) - stopped
                    if factor is None:
                        self.assertAlmostEqual(driving, left, delta=2.0 * len(p["stops"]) + 1.0)
                    else:
                        # The clock is taken to run out three-quarters of the way round the last lap,
                        # and the laps that begin in that time are planned (laps_after_change): from a
                        # quarter of a lap short, to less than one lap on the new kind more than that.
                        # (Before: 1870 s, a whole 110 s lap over.)
                        slack = 2.0 * len(p["stops"]) + 1.0          # the stop times are shown rounded
                        self.assertGreaterEqual(driving, left - 0.25 * lap - slack)
                        self.assertLess(driving, left - 0.25 * lap + lap / factor + slack)

    def test_laps_after_change(self):
        cases = {(11, 1.08): 12, (8, 1.064): 9, (8, 1.02): 8, (8, 1.033): 9, (8, None): 8, (8, 0.95): 8,
                 (3, 1.07): 3, (0.2, 1.5): 0.2}
        for (laps, factor), want in cases.items():
            self.assertEqual(laps_after_change(laps, factor), want, (laps, factor))


class WearByConditionTests(unittest.TestCase):
    def test_rates_for_a_condition_this_session_then_history_then_the_other_track_state(self):
        t = TyreTracker()
        self.assertEqual(t.rates_for("wet-wet"), ([None] * 4, None))
        t.seed("wet-wet", [2.0, 2.0, 1.5, 1.5])
        self.assertEqual(t.rates_for("wet-wet"), ([2.0, 2.0, 1.5, 1.5], "history"))
        for w in t._window("wet-dry"):
            w.extend([3.0] * 3)
        self.assertEqual(t.rates_for("wet-dry")[1], "laps")
        self.assertEqual(t.rates_for("wet-wet")[1], "history")                    # its own seed first
        del t.seeds["wet-wet"]
        rates, src = t.rates_for("wet-wet")
        self.assertEqual(src, "other conditions")
        self.assertEqual(rates, t.rates("wet-dry"))


def new_slicks_in(words: str) -> bool:
    """A change to slicks as said: by the game's name for the car's dry compound ("All New Mediums."),
    and with no name by the name the plans give slicks with none (also "All New Mediums."): never
    "All New Slicks.", which is no compound."""
    return "All New Mediums." in words and "All New Slicks." not in words


def call_state(*, lap=7, frac=0.2, t=100.0, in_pit=False, stop_lap=10, xo=None, weather=None, take=None,
               compounds=None):
    stop = {"lap": stop_lap, "in_laps": 3.0, "add_l": 20.0, "energy_to_pct": 100, "new_tyres": True,
            "est_stop_s": 70, **(take or {})}
    plans = [{"id": "A", "key": "long", "name": "Run long", "stop_count": 1, "tyre_risk": False,
              "stops": [dict(stop)] if stop_lap else []}]
    if xo and xo.get("call") == "box":
        plans.append({"id": "B", "key": "now", "name": "Box for wets", "stop_count": 1, "tyre_risk": False,
                      "crossover_box": True, "stops": [dict(stop, lap=lap, compound="wet", compound_change=True)]})
    state = {"session": {"elapsed_s": t, "finished": False}, "player": {"id": 1, "lap": lap, "in_pit": in_pit},
             "cars": [{"id": 1, "frac": frac}], "plans": plans, "call": {"recommended": "A"}, "guide": None,
             "tyres": None, "crossover": xo, "weather": weather, "compounds": compounds}
    state["next_stop"] = next_stop(state)
    return state


# A GT3 in Le Mans Ultimate on wets: Mediums and Wets only. Its dry compound is known: "Mediums".
GT3_ON_WETS = {"player": {"name": "Wet", "cat": "wet"}, "available": ["Medium", "Wet"]}


BOX = {"status": "box", "call": "box", "to": "wet", "to_word": "wets", "episode": 1, "gain_s_per_lap": 4.4,
       "evidence": "rivals", "thin": False, "menu_warning": None}
NEXT = dict(BOX, status="next_stop", call=None)


def run_calls(calls, make, t0=100.0, seconds=6.0, **kw):
    said = []
    t = t0
    while t <= t0 + seconds:
        said += calls.update(make(t=t, **kw))
        t += 0.5
    return said


class CrossoverCallTests(unittest.TestCase):
    def test_evidence_words(self):
        self.assertEqual(cross_evidence_words(BOX), "Wets 4 seconds a lap quicker.")
        self.assertEqual(cross_evidence_words(dict(BOX, gain_s_per_lap=0.4)), "Wets quicker.")
        self.assertEqual(cross_evidence_words(dict(BOX, gain_s_per_lap=1.2, thin=True)),
                         "Wets 1 second a lap quicker. Tyres not confirmed.")
        self.assertEqual(cross_evidence_words(dict(BOX, evidence="assumed", thin=True)), "Your lap times only.")
        self.assertEqual(cross_evidence_words(dict(BOX, evidence="history", thin=True)), "Earlier sessions only.")
        # The dry kind by the car's own dry compound ("Mediums"); "Slicks" only when it is not known.
        self.assertEqual(cross_evidence_words(dict(BOX, to="dry", gain_s_per_lap=3.6), "Mediums"),
                         "Mediums 4 seconds a lap quicker.")
        self.assertEqual(cross_evidence_words(dict(BOX, to="dry", gain_s_per_lap=3.6)), "Slicks 4 seconds a lap quicker.")

    def test_back_to_the_dry_kind_the_calls_name_the_dry_compound(self):
        # "Box for Mediums. Mediums 3 seconds a lap quicker.", never "Box for slicks." when the car's
        # dry compound is known; the reminder "Box, box. Box for Mediums.".
        to_dry = dict(BOX, to="dry", to_word="Mediums", gain_s_per_lap=3.2)
        calls = PitCalls()
        said = run_calls(calls, call_state, xo=to_dry, compounds=GT3_ON_WETS)
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("Box for Mediums. Mediums 3 seconds a lap quicker. "), said)
        calls = PitCalls()
        said = run_calls(calls, call_state, xo=to_dry, compounds=GT3_ON_WETS, lap=10, frac=0.2)
        self.assertTrue(said[0].startswith("Box for Mediums. Mediums 3 seconds a lap quicker."), said)
        self.assertEqual(run_calls(calls, call_state, t0=120.0, xo=to_dry, compounds=GT3_ON_WETS, lap=10, frac=0.8),
                         ["Box, box. Box for Mediums."])
        # At the next stop, and taken back: by the compound too.
        calls = PitCalls()
        nxt = dict(NEXT, to="dry", to_word="Mediums")
        self.assertEqual(run_calls(calls, call_state, xo=nxt, compounds=GT3_ON_WETS, lap=6), ["Mediums at the next stop."])
        self.assertEqual(run_calls(calls, call_state, t0=120.0, xo=dict(nxt, status="watch"), compounds=GT3_ON_WETS,
                                   lap=6), ["No Mediums after all. Box lap 10. All New Wets."])
        # The car's dry compound not known (no name, no list): "slicks".
        calls = PitCalls()
        self.assertEqual(run_calls(calls, call_state, xo=dict(nxt, to_word="slicks"), lap=6), ["Slicks at the next stop."])

    def test_take_words_name_the_tyres(self):
        self.assertEqual(take_words({"add_l": 0, "new_tyres": True, "compound": "wet", "compound_change": True}),
                         "No fuel. All New Wets.")
        # A change to slicks with no name for them: the car's dry compound as the plans name it with
        # none (a GT3 in Le Mans Ultimate: Mediums), never "All New Slicks.".
        self.assertEqual(take_words({"add_l": 0, "new_tyres": True, "compound": "dry", "compound_change": True}),
                         "No fuel. All New Mediums.")
        # ... and by the name of the tyres on the car when they are of that kind.
        self.assertEqual(take_words({"add_l": 0, "new_tyres": True, "compound": "dry", "compound_change": True},
                                    "Soft"), "No fuel. All New Softs.")
        self.assertEqual(take_words({"add_l": 0, "new_tyres": True, "compound": "dry", "compound_change": True},
                                    "Wet"), "No fuel. All New Mediums.")
        self.assertEqual(take_words({"add_l": 0, "new_tyres": True, "compound": "wet", "compound_change": False}),
                         "No fuel. All New Tyres.")

    def test_box_for_wets_is_urgent_settles_and_is_said_once(self):
        calls = PitCalls()
        said = run_calls(calls, call_state, xo=BOX)
        self.assertEqual(said, ["Box for wets. Wets 4 seconds a lap quicker. Energy to 100 percent. Fuel, 20 litres. "
                                "All New Wets."])
        self.assertTrue(said[0].urgent)
        self.assertEqual(run_calls(calls, call_state, t0=110.0, xo=BOX), [])          # once
        # It must hold for the settle time: a flicker says nothing.
        calls = PitCalls()
        self.assertEqual(calls.update(call_state(t=100.0, xo=BOX)), [])
        self.assertEqual(calls.update(call_state(t=101.0, xo=None)), [])
        self.assertEqual(calls.update(call_state(t=102.0, xo=BOX)), [])

    def test_box_for_wets_is_one_call_with_the_box_call_and_the_reminder_follows(self):
        calls = PitCalls()
        said = run_calls(calls, call_state, xo=BOX, lap=10, frac=0.2)
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("Box for wets. Wets 4 seconds a lap quicker."))
        self.assertNotIn("Box this lap", said[0])
        self.assertEqual(run_calls(calls, call_state, t0=120.0, xo=BOX, lap=10, frac=0.8), ["Box, box. Box for wets."])

    def test_wets_at_the_next_stop_then_the_pit_menu(self):
        calls = PitCalls()
        xo = dict(NEXT, menu_warning="Pit menu: set New Wet")
        said = run_calls(calls, call_state, xo=xo, lap=6)           # (4 laps out: no countdown call)
        self.assertEqual(said, ["Wets at the next stop.", "Set wets in the pit menu."])
        self.assertTrue(all(c.urgent for c in said))
        self.assertEqual(run_calls(calls, call_state, t0=120.0, xo=xo, lap=6), [])
        # A new episode is a new call.
        self.assertEqual(run_calls(calls, call_state, t0=140.0, xo=dict(NEXT, episode=2), lap=6),
                         ["Wets at the next stop."])
        # Not when the stop is next lap (the countdown says it), and the pit menu only after the call.
        calls = PitCalls()
        self.assertNotIn("Wets at the next stop.", run_calls(calls, call_state, xo=NEXT, lap=9))

    def test_weather_calls_are_info_once_each_and_after_a_pit_call(self):
        calls = PitCalls()
        rain = {"raining": True, "drying": False, "episodes": {"rain": 1}}
        said = run_calls(calls, call_state, weather=rain, lap=10)
        self.assertEqual(said, ["Box this lap. Energy to 100 percent. Fuel, 20 litres. All New Tyres.", "Rain starting."])
        self.assertEqual([c.urgent for c in said], [True, False])
        self.assertEqual(run_calls(calls, call_state, t0=120.0, weather=rain, lap=11, stop_lap=None), [])
        stop = {"raining": False, "drying": True, "episodes": {"rain": 1, "rain_stop": 1, "drying": 1}}
        self.assertEqual(run_calls(calls, call_state, t0=140.0, weather=stop, lap=11, stop_lap=None),
                         ["Rain stopping.", "Track drying."])
        again = {"raining": True, "drying": False, "episodes": {"rain": 2, "rain_stop": 1, "drying": 1}}
        self.assertEqual(run_calls(calls, call_state, t0=160.0, weather=again, lap=11, stop_lap=None),
                         ["Rain starting."])

    def test_a_change_of_tyres_after_the_box_call_is_said(self):
        # F5: "Keep these tyres." said, then the plan fits the dry kind at this stop: "Box for
        # Mediums." (the car's dry compound), and the reminder names them by the compound's name too
        # ("All New Mediums.", never "All New Slicks.").
        calls = PitCalls()
        said = run_calls(calls, call_state, lap=10, frac=0.2, take={"new_tyres": False}, compounds=GT3_ON_WETS)
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("Box this lap.") and said[0].endswith("Keep These Tyres."), said[0])
        slicks = {"new_tyres": True, "compound": "dry", "compound_change": True}
        self.assertEqual(run_calls(calls, call_state, t0=110.0, lap=10, frac=0.4, take=slicks, compounds=GT3_ON_WETS),
                         ["Box for Mediums."])
        self.assertEqual(run_calls(calls, call_state, t0=120.0, lap=10, frac=0.8, take=slicks, compounds=GT3_ON_WETS),
                         ["Box, box. All New Mediums."])
        # The stop's own compound name first ("Box for Softs.").
        calls = PitCalls()
        run_calls(calls, call_state, lap=10, frac=0.2, take={"new_tyres": False}, compounds=GT3_ON_WETS)
        softs = dict(slicks, compound_name="Soft")
        self.assertEqual(run_calls(calls, call_state, t0=110.0, lap=10, frac=0.4, take=softs, compounds=GT3_ON_WETS),
                         ["Box for Softs."])
        # With no compound known at all: "Box for slicks.".
        calls = PitCalls()
        run_calls(calls, call_state, lap=10, frac=0.2, take={"new_tyres": False})
        self.assertEqual(run_calls(calls, call_state, t0=110.0, lap=10, frac=0.4, take=slicks), ["Box for slicks."])
        # No change: the reminder as before.
        calls = PitCalls()
        run_calls(calls, call_state, lap=10, frac=0.2)
        self.assertEqual(run_calls(calls, call_state, t0=120.0, lap=10, frac=0.8), ["Box, box. Box this lap."])

    def test_a_late_box_call_is_not_followed_by_the_reminder(self):
        # F11: the box call itself came past the reminder point: it was the reminder.
        calls = PitCalls()
        said = run_calls(calls, call_state, xo=BOX, lap=10, frac=0.8)
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("Box for wets."))
        self.assertEqual(run_calls(calls, call_state, t0=110.0, xo=BOX, lap=10, frac=0.9), [])

    def test_a_driver_who_stays_out_hears_the_call_once_then_reminders(self):
        # F12: the full call once an episode; then "Box, box. Box for wets." once a lap.
        calls = PitCalls()
        self.assertEqual(len(run_calls(calls, call_state, xo=BOX, lap=10, frac=0.2)), 1)
        self.assertEqual(run_calls(calls, call_state, t0=120.0, xo=BOX, lap=10, frac=0.8), ["Box, box. Box for wets."])
        for lap, t0 in ((11, 200.0), (12, 300.0)):
            self.assertEqual(run_calls(calls, call_state, t0=t0, xo=BOX, lap=lap, frac=0.2), [])
            self.assertEqual(run_calls(calls, call_state, t0=t0 + 50.0, xo=BOX, lap=lap, frac=0.8),
                             ["Box, box. Box for wets."])

    def test_a_locked_plan_that_stops_later_hears_the_news_not_a_second_instruction(self):
        # F7: the crossover says box, the locked plan stops on lap 13 (engineer.py holds the call).
        calls = PitCalls()
        locked = dict(BOX, call=None, locked_stop_lap=13, menu_warning="Pit menu: set New Wet")
        said = run_calls(calls, call_state, xo=locked, lap=7, stop_lap=13)        # (6 laps out: no countdown)
        self.assertEqual(said, ["Wets quicker. Locked plan stops lap 13.", "Set wets in the pit menu."])
        self.assertFalse(any(w.startswith("Box") for w in said))
        self.assertEqual(run_calls(calls, call_state, t0=120.0, xo=locked, lap=7, stop_lap=13), [])
        none = dict(locked, locked_stop_lap=None, menu_warning=None)
        self.assertEqual(run_calls(PitCalls(), call_state, xo=none, lap=10, stop_lap=None),
                         ["Wets quicker. Locked plan has no stop."])
        # At the locked stop the call is the box call, with the wets.
        said = run_calls(calls, call_state, t0=300.0, xo=BOX, lap=13, stop_lap=13)
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("Box for wets."))

    def test_next_stop_follows_the_box_for_wets_plan(self):
        n = call_state(xo=BOX, lap=7)["next_stop"]
        self.assertEqual((n["plan_id"], n["plan_name"], n["lap"], n["laps_until"]), ("B", "Box for wets", 7, 0))
        self.assertEqual(call_state(xo=NEXT, lap=7)["next_stop"]["plan_id"], "A")


class StrategistTests(unittest.TestCase):
    def test_the_box_for_wets_plan_is_the_pick(self):
        plans = [{"id": "A", "key": "long", "name": "Run long", "idea": "", "est_time_cost_s": 40.0,
                  "stops": [{"lap": 20}], "stop_count": 1, "tyre_risk": False},
                 {"id": "B", "key": "now", "name": "Box for wets", "idea": "", "est_time_cost_s": 60.0,
                  "stops": [{"lap": 10}], "stop_count": 1, "tyre_risk": False, "crossover_box": True}]
        self.assertEqual(strategist.pick(plans)["id"], "B")
        call = strategist.fallback_call(plans, "")
        self.assertEqual(call["recommended"], "B")
        self.assertIn("lap times say the other tyres are quicker", str(call))

    def test_pit_now_for_the_other_tyres_is_not_left_out_as_no_hurry(self):
        # F2: waiting a lap looks cheap, but every lap to the planned stop on the wrong tyres is not.
        long = {"id": "A", "key": "long", "name": "Run long", "idea": "", "est_time_cost_s": 100.0,
                "stops": [{"lap": 20}], "stop_count": 1, "tyre_risk": False, "change_to": "wet",
                "compound_cost_s": 60.0}
        now = {"id": "B", "key": "now", "name": "Pit now", "idea": "", "est_time_cost_s": 70.0,
               "stops": [{"lap": 10}], "stop_count": 1, "tyre_risk": False, "change_to": "wet",
               "compound_cost_s": 4.0, "wait_costs_s": 1.0}
        self.assertEqual(strategist.pick([long, now])["id"], "B")
        plain = [dict(long, change_to=None, compound_cost_s=0.0, est_time_cost_s=72.0),
                 dict(now, change_to=None, compound_cost_s=0.0)]
        self.assertEqual(strategist.pick(plain)["id"], "A")                        # as before: no hurry

    def test_system_explains_the_new_fields(self):
        s = strategist.SYSTEM
        for words in ("no forecast", "crossover", "thin", "compound_change", "compound_cost_s", "Box for wets"):
            self.assertIn(words, s)
        self.assertIn("do not add, remove or\nre-time one", s)
        for key in ("`worth_s`", "`benefit_s`", "`extra_stop_s`", "`margin_s`", "`why`"):   # F15: the sum
            self.assertIn(key, s)


class RaceTests(unittest.TestCase):
    """Whole simulated races through the Engineer and the spoken calls."""

    @staticmethod
    def race(minutes, seed, weather=None, **kw):
        sim = Simulator(race_minutes=minutes, seed=seed, weather=weather, **kw)
        eng = Engineer(log_dir=None)
        calls = PitCalls()
        out = {"said": [], "cats": [], "states": [], "xo_at_call": {}, "summary": None, "plans_seen": []}
        i = 0
        while not sim.finished:
            sim.step(0.5)
            st = eng.update(sim.snapshot())
            sim.follow(eng.orders)
            sim.advise(st.get("next_stop"), crossover=st.get("crossover"))
            for c in calls.update(st):
                out["said"].append((round(sim.t, 1), str(c), c.urgent))
                out["xo_at_call"][str(c)] = dict(st["crossover"] or {})
                out["states"].append((str(c), st["call"]["headline"], st["next_stop"].get("plan_name")))
            cat = (st.get("compounds") or {}).get("player", {}).get("cat")
            if cat and (not out["cats"] or out["cats"][-1] != cat):
                out["cats"].append(cat)
            if i % 10 == 0:
                out["plans_seen"].append((round(sim.t, 1), st["call"]["headline"], st["call"]["recommended"],
                                          [(p["id"], p["key"], p["est_time_cost_s"], [s["lap"] for s in p["stops"]])
                                           for p in st["plans"]]))
                if out["summary"] is None and (st.get("crossover") or {}).get("status") in ("next_stop", "box"):
                    out["summary"] = eng.summary(st)
            i += 1
        out["sim"] = sim
        return out

    @classmethod
    def setUpClass(cls):
        cls.wet = cls.race(60, 7, "rain-at:10,dry-at:30", follow_calls=True, exact_pits=True)
        cls.late = cls.race(75, 7, "rain-at:22,dry-at:38", follow_calls=True, exact_pits=True)

    def words(self, r):
        return [w for _t, w, _u in r["said"]]

    def first(self, words, test):
        return next(i for i, w in enumerate(words) if test(w))

    def test_rain_starting_then_wets_then_rain_stopping_then_slicks(self):
        words = self.words(self.wet)
        for once in ("Rain starting.", "Rain stopping.", "Track drying."):
            self.assertEqual(words.count(once), 1, once)
        rain = words.index("Rain starting.")
        wets = self.first(words, lambda w: w in ("Wets at the next stop.",) or w.startswith("Box for wets"))
        new_wets = self.first(words, lambda w: "All New Wets." in w)
        stop = words.index("Rain stopping.")
        drying = words.index("Track drying.")
        # (Said with the stop when the change is for a stop a lap or less away: "Box this lap ... All New
        # Mediums.", the game's name for the car's slicks. The calls name the dry compound too:
        # "Mediums at the next stop.", "Box for Mediums.", never "slicks".)
        slicks = self.first(words, lambda w: w == "Mediums at the next stop." or w.startswith("Box for Mediums")
                            or new_slicks_in(w))
        self.assertFalse([w for w in words if "slicks" in w.lower()], words)
        new_slicks = self.first(words, new_slicks_in)
        self.assertLess(rain, wets)
        self.assertLessEqual(wets, new_wets)
        self.assertLess(new_wets, stop)
        self.assertLess(stop, drying)
        self.assertLess(drying, slicks)
        self.assertLessEqual(slicks, new_slicks)
        # The player went to wets and back to slicks.
        self.assertEqual(self.wet["cats"], ["dry", "wet", "dry"])
        # The weather is information; the tyre calls are pit calls.
        urgent = {w: u for _t, w, u in self.wet["said"]}
        self.assertFalse(urgent["Rain starting."])
        self.assertTrue(urgent[words[wets]])

    def test_the_call_for_wets_waits_for_rivals_on_wets(self):
        words = self.words(self.wet)
        call = words[self.first(words, lambda w: w == "Wets at the next stop." or w.startswith("Box for wets"))]
        xo = self.wet["xo_at_call"][call]
        self.assertEqual((xo["to"], xo["evidence"], xo["thin"]), ("wet", "rivals", False))
        self.assertGreaterEqual(xo["sectors"], 3)
        self.assertGreater(xo["gain_s_per_lap"], 0)
        self.assertTrue(xo["cars"])

    def test_box_for_wets_as_one_call_and_wets_fitted(self):
        words = self.words(self.late)
        i = self.first(words, lambda w: w.startswith("Box for wets."))
        self.assertIn("All New Wets.", words[i])
        self.assertRegex(words[i], r"^Box for wets\. Wets \d+ seconds? a lap quicker\.")
        self.assertEqual(sum(w.startswith("Box for wets.") for w in words), 1)
        # Where the car comes out follows as calls of its own (one lap and half a lap before the pit entry).
        rest = [w for w in words[i + 1:] if not w.startswith("Rejoin P")]
        self.assertEqual(rest[0], "Box, box. Box for wets.")
        self.assertNotIn("Box this lap.", " ".join([words[i], rest[0]]))
        said, headline, plan = next(s for s in self.late["states"] if s[0] == words[i])
        self.assertEqual((headline, plan), ("BOX FOR WETS", "Box for wets"))
        self.assertEqual(self.late["cats"], ["dry", "wet", "dry"])

    def test_claude_gets_the_weather_the_compounds_and_the_crossover(self):
        s = self.wet["summary"]
        self.assertIsNotNone(s)
        self.assertTrue(s["weather"]["raining"])
        self.assertIsNotNone(s["weather"]["rain_since_min"])
        self.assertEqual(s["tyre_compound"], {"name": "Medium", "cat": "dry"})
        cats = {c["cat"] for c in s["class_compounds"]}
        self.assertIn("wet", cats)
        self.assertTrue(all(set(c) == {"number", "cat", "from", "since_lap"} for c in s["class_compounds"]))
        xo = s["crossover"]
        self.assertEqual(set(xo), {"status", "to", "gain_s_per_lap", "gain_se_s", "evidence", "thin", "cars", "laps",
                                   "horizon_laps", "benefit_s", "extra_stop_s", "margin_s", "worth_s", "text", "why"})
        # The sum behind worth_s, and why in words (F15).
        if xo["worth_s"] is not None:
            self.assertAlmostEqual(xo["worth_s"], xo["benefit_s"] - xo["extra_stop_s"] - xo["margin_s"], delta=0.2)
            self.assertTrue(xo["why"].startswith("Worth "))
        self.assertEqual(xo["to"], "wet")
        self.assertIn("history", s)

    def test_a_dry_race_says_nothing_about_weather_or_tyre_kinds_and_plans_as_before(self):
        # Recorded from the code before the crossover (0.4.0): the same race must come out the same.
        r = self.race(40, 1, exact_pits=True)
        words = self.words(r)
        for w in words:
            self.assertNotRegex(w, r"Rain|drying|wets|slicks|inters|pit menu")
        # (A local yellow ahead, yellows.py, and a stopped or slow car ahead, hazards.py, are said too: news,
        # not about the stop, and new since 0.4.0.)
        news = ("Yellow in ", "Stopped car", "Slow car")
        self.assertEqual([(t, w) for t, w, u in r["said"] if u and not w.startswith(news)], [
            # Each countdown call says the stop as it stands then (from 5 laps out; with nothing locked
            # the recommended plan's fill moves a point as the laps come in).
            (726.5, "Box in 5 laps. Energy to 93 percent. Fuel, 2 litres. Keep These Tyres."),
            (934.0, "Box in 3 laps. Energy to 92 percent. Fuel, 2 litres. Keep These Tyres."),
            (1143.0, "Box next lap. Energy to 92 percent. Fuel, 2 litres. Keep These Tyres."),
            (1246.0, "Box this lap. Energy to 93 percent. Fuel, 2 litres. Keep These Tyres."),
            # Straight after it, a call of its own, and half a lap before the pit entry. Nobody has stopped
            # yet and there is no earlier race here, but every car started full: a car of the class can
            # run no further than a tank (the player's laps on a full tank), so the cars just behind the
            # player stop on this lap too. Their stands are not known (30 s give or take 10 assumed), so
            # it is a range: the car came out P3. It said "P7 if the cars ahead stay out" when they were
            # taken to stay out: those cars were behind on the road and boxed after the player on the
            # same lap as their tanks ran dry (none was in the pits at the call). It said P2 when every car
            # was taken to stop when the player's own plan did, which is still not done. A tank is only the
            # latest a car can stop: the cars still ahead could stop sooner, and nothing seen says when, so
            # it says so (a field on shorter stints than its tanks would come out higher than said).
            (1246.5, "Rejoin P1 to P4 in class if the cars ahead stay out."),
            (1287.5, "Rejoin P1 to P4 in class if the cars ahead stay out."),
            (1322.5, "Box, box. Box this lap.")])
        seen = {t: rest for t, *rest in r["plans_seen"]}
        self.assertEqual(seen[300.5], ["Plan A: Run long.", "A", [("A", "long", 48.8, [13]), ("B", "now", 61.9, [3, 16])]])
        self.assertEqual(seen[1000.5], ["Plan A: Run long.", "A", [("A", "long", 48.7, [13]), ("B", "now", 64.7, [10, 23]),
                                                                   ("C", "tyres", 66.7, [13])]])
        self.assertEqual(seen[2000.5], ["Plan A: Run to the finish.", "A", [("A", "long", 0.0, [])]])
        self.assertEqual([r["sim"].player.pit_stops, r["sim"].player.laps], [1, 22])
        self.assertEqual(r["cats"], ["dry"])


class LockedPlanRaceTests(unittest.TestCase):
    """F7: a plan locked on lap 4, before the rain, that stops later than the crossover's box call."""

    @classmethod
    def setUpClass(cls):
        sim = Simulator(race_minutes=60, seed=7, weather="rain-at:10:0.9", follow_calls=True, exact_pits=True)
        eng, calls = Engineer(log_dir=None), PitCalls()
        cls.said, cls.at, cls.cats = [], {}, []
        locked = None
        while not sim.finished:
            sim.step(0.5)
            st = eng.update(sim.snapshot())
            if locked is None and st["plans"] and st["player"]["lap"] >= 4:
                locked = st["plans"][-1]["id"]
                eng.select_plan(locked)
            sim.follow(eng.orders)
            sim.advise(st.get("next_stop"), crossover=st.get("crossover"))
            for c in calls.update(st):
                cls.said.append((st["player"]["lap"], str(c)))
                cls.at[str(c)] = (dict(st["crossover"] or {}), dict(st.get("guide") or {}), st["call"]["headline"])
            cat = (st.get("compounds") or {}).get("player", {}).get("cat")
            if cat and (not cls.cats or cls.cats[-1] != cat):
                cls.cats.append(cat)

    def test_the_lap_times_are_news_and_the_box_call_comes_at_the_locked_stop(self):
        news = [(lap, w) for lap, w in self.said if w.startswith("Wets quicker. Locked plan stops lap")]
        self.assertEqual(len(news), 1, self.said)
        lap, words = news[0]
        stop = int(re.search(r"lap (\d+)\.$", words).group(1))
        self.assertLess(lap, stop)
        xo, guide, _headline = self.at[words]
        self.assertEqual((xo["status"], xo["call"], xo["locked_stop_lap"]), ("box", None, stop))
        self.assertTrue(guide["alt"] and guide["alt"]["id"])                    # "Box for wets" offered to lock
        # No second instruction before the locked stop; there, the box call with the wets.
        self.assertFalse([w for l, w in self.said if l < stop and w.startswith("Box for wets")])
        box = [(l, w) for l, w in self.said if w.startswith("Box for wets.")]
        self.assertEqual(box[0][0], stop)
        self.assertIn("All New Wets.", box[0][1])
        self.assertEqual(self.cats[:2], ["dry", "wet"])


class RivalsOnSlicksRaceTests(unittest.TestCase):
    """The planned stop comes while the track dries, class rivals already on slicks and none of
    their laps clean yet: slicks are fitted there. Before, the stop kept the wets and "Box for
    Mediums." came two laps later, a stop of its own (seed 4: three stops, now two)."""

    @classmethod
    def setUpClass(cls):
        cls.r = RaceTests.race(60, 4, "rain-at:10,dry-at:30", follow_calls=True, exact_pits=True)

    def test_slicks_at_the_planned_stop_and_no_extra_stop(self):
        r = self.r
        words = [w for _t, w, _u in r["said"]]
        self.assertEqual(r["cats"], ["dry", "wet", "dry"])
        self.assertEqual(r["sim"].player.pit_stops, 2)
        self.assertFalse([w for w in words if w.startswith(("Box for slicks.", "Box for Mediums."))], words)
        box = next(w for w in words if w.startswith("Box this lap.") and new_slicks_in(w))
        xo = r["xo_at_call"][box]
        self.assertEqual((xo["status"], xo["to"], xo["evidence"], xo["thin"]), ("next_stop", "dry", "switched", True))
        self.assertGreaterEqual(len(xo["cars"]), 2)
        self.assertRegex(xo["text"], r"^Cars #\d+, #\d+.* on Mediums already, track \d+ % wet and drying\. "
                                     r"No lap times yet\. Thin evidence\.$")


class SlicksStopFuelRaceTests(unittest.TestCase):
    """The stop for slicks after wets is sized for the laps that fit on slicks (60 minutes, rain at 10,
    dry at 30, the car boxing when told). Before, it took energy for the laps on the wets' lap times
    (70 % at seed 4, for eight laps): on slicks nine fitted, the plans then said "Save to cut a stop"
    and "Box this lap. Energy to 19 percent" was called on the last lap."""

    @staticmethod
    def race(seed, max_laps=None):
        """`max_laps`: the race also reports this lap limit, the clock running too (LMU and iRacing
        send both)."""
        sim = Simulator(race_minutes=60, seed=seed, weather="rain-at:10,dry-at:30", follow_calls=True)
        eng, calls = Engineer(log_dir=None), PitCalls()
        out = {"said": [], "stops": [], "after": [], "from": set(), "laps": set(), "eng": eng}
        was, stop = False, None
        while not sim.finished:
            sim.step(0.5)
            snap = sim.snapshot()
            if max_laps:
                snap = dataclasses.replace(snap, extra=dict(snap.extra, max_laps=max_laps,
                                                            clock_left_s=snap.time_left_s))
            st = eng.update(snap)
            sim.follow(eng.orders)
            sim.advise(st.get("next_stop"), crossover=st.get("crossover"))
            p = st["player"]
            for c in calls.update(st):
                out["said"].append((p["lap"], str(c)))
            if p["in_pit"] and not was:
                stop = {"lap": p["lap"], "take": dict(st["next_stop"].get("take") or {})}
                out["stops"].append(stop)
            if was and not p["in_pit"]:
                stop.update(energy_out=sim.player.energy, epl=p["energy_per_lap"])
            was = p["in_pit"]
            if len(out["stops"]) == 2 and not p["in_pit"] and "energy_out" in stop:
                out["after"].append([(q["key"], q["stop_count"]) for q in st["plans"]])
                out["from"].add(p["avg_lap_from"])
                if p["race_laps"] is not None and not p["finished"]:
                    out["laps"].add(p["race_laps"])
        out["sim"] = sim
        return out

    @classmethod
    def setUpClass(cls):
        cls.runs = {seed: cls.race(seed) for seed in (4, 14)}

    def test_the_stop_for_slicks_takes_energy_for_the_laps_on_slicks(self):
        for seed, r in self.runs.items():
            with self.subTest(seed=seed):
                self.assertEqual(len(r["stops"]), 2)
                wets, slicks = r["stops"]
                self.assertEqual((wets["take"]["compound"], slicks["take"]["compound"]), ("wet", "dry"))
                self.assertTrue(slicks["take"]["compound_change"])
                # Enough for every lap the race was forecast to run after it, with the plans' half-lap margin.
                laps_after = max(r["laps"]) - slicks["lap"]
                self.assertGreaterEqual(slicks["energy_out"], (laps_after + 0.5) * slicks["epl"])
                self.assertGreaterEqual(slicks["take"]["energy_to_pct"], 78)
                # Just after the change, the lap time expected on slicks, then the laps on them.
                self.assertIn("expected", r["from"])
                self.assertIn("laps", r["from"])

    def test_no_stop_or_saving_after_it_and_no_splash_on_the_last_lap(self):
        for seed, r in self.runs.items():
            with self.subTest(seed=seed):
                slicks_lap = r["stops"][1]["lap"]
                for plans in r["after"]:                     # (none once the clock has run out)
                    self.assertIn(plans, ([("long", 0)], []))
                late = [w for lap, w in r["said"] if lap > slicks_lap and ("Box" in w or "box" in w)]
                self.assertEqual(late, [])
                self.assertEqual(r["sim"].player.pit_stops, 2)
                self.assertGreater(r["sim"].player.energy, 7.0)      # a lap's worth left when the clock ran out

    def test_a_lap_limit_the_clock_comes_before_changes_nothing(self):
        # LMU and iRacing send a lap limit with the clock. When the clock ends the race first it is a
        # timed race all the same: the stop for slicks is sized for the laps that fit on slicks.
        # (Before, any lap limit made it a race of so many laps: 70 % at seed 4, then a splash.)
        r, plain = self.race(4, max_laps=500), self.runs[4]
        self.assertTrue(r["eng"].race_length.clock_binds)
        self.assertEqual([(s["lap"], s["take"]) for s in r["stops"]], [(s["lap"], s["take"]) for s in plain["stops"]])
        self.assertEqual(r["said"], plain["said"])
        self.assertEqual(r["sim"].player.pit_stops, 2)


class BoxPlanCostRaceTests(unittest.TestCase):
    """The crossover weighs stopping now on the stops the plans will show: the laps after the change
    on the new kind (how many fit, its burn). Before, it weighed them on the old kind's laps, so it
    could say "Box for Mediums" when the plans, sized for slicks, cost that stop slower (a third stop
    at start-wet:0.5 seed 15, 35 s slower than the cheapest plan), and "Mediums at the next stop."
    came first on the same lap. (Mediums: the simulated GT3's dry compound, as the calls name it.)"""

    @staticmethod
    def race(seed):
        sim = Simulator(race_minutes=60, seed=seed, weather="start-wet:0.5", follow_calls=True)
        eng, calls = Engineer(log_dir=None), PitCalls()
        out = {"said": [], "box": []}
        while not sim.finished:
            sim.step(0.5)
            st = eng.update(sim.snapshot())
            sim.follow(eng.orders)
            sim.advise(st.get("next_stop"), crossover=st.get("crossover"))
            for c in calls.update(st):
                out["said"].append((st["player"]["lap"], str(c)))
            box = next((p for p in st["plans"] if p.get("crossover_box")), None)
            if box:
                others = [p["est_time_cost_s"] for p in st["plans"] if p is not box]
                out["box"].append((st["player"]["lap"], box["name"], box["est_time_cost_s"], min(others, default=None)))
        out["sim"] = sim
        return out

    @classmethod
    def setUpClass(cls):
        cls.runs = {seed: cls.race(seed) for seed in (4, 15)}

    def test_the_box_plan_is_never_costed_slower_than_another(self):
        for seed, r in self.runs.items():
            with self.subTest(seed=seed):
                self.assertTrue(r["box"])
                for lap, name, cost, other in r["box"]:
                    self.assertEqual(name, "Box for Mediums")
                    if other is not None:
                        self.assertLessEqual(cost, other, (lap, cost, other))

    def test_the_box_call_is_not_on_the_lap_of_the_next_stop_call(self):
        for seed, r in self.runs.items():
            with self.subTest(seed=seed):
                nxt = [lap for lap, w in r["said"] if w == "Mediums at the next stop."]
                box = [lap for lap, w in r["said"] if w.startswith("Box for Mediums.")]
                if seed == 15:
                    # The pit lane is now the one the other cars lost in it (12 s, from their stops for
                    # slicks on laps 3 to 5), not the 32 s assumed: stopping now for slicks costs 20 s
                    # less, and on lap 7 it becomes worth it as the track dries (worth -4.8 s at the start
                    # of the lap, +0.7 s at three quarters). "Mediums at the next stop." then "Box for
                    # Mediums." on that lap is that, said in that order -- not the stop costed slower.
                    said = [w for _lap, w in r["said"]]
                    self.assertLess(said.index("Mediums at the next stop."),
                                    next(i for i, w in enumerate(said) if w.startswith("Box for Mediums.")))
                else:
                    self.assertFalse(set(nxt) & set(box), r["said"])
                self.assertEqual(r["sim"].player.pit_stops, 2)


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")

    def test_box_for_wets_in_the_big_call_after_box_now(self):
        start = self.pit.index("function drawCall")
        body = self.pit[start:self.pit.index("\n}", start)]
        box_now = body.index("head = 'BOX NOW'")
        box_for = body.index("head = 'BOX FOR ' + (xo.to_word || 'tyres').toUpperCase()")
        self.assertLess(box_now, box_for)
        self.assertLess(box_for, body.index("head = 'No plan yet'"))
        self.assertIn("xo.call === 'box' && !p.in_pit", body)
        self.assertIn("tyreMenu", body)

    def test_the_weather_chip_says_the_percentage_is_the_track_s(self):
        # F14: "Drizzle · track 40 %", never "Drizzle 40 %" (read as the rain's).
        self.assertIn("(w.rain_words || 'Rain') + (pct ? ' · track' + pct : '')", self.pit)

    def test_a_locked_plan_shows_the_lap_times_as_news(self):
        # F7: the big call keeps the locked plan's countdown; the crossover is a note under it.
        self.assertIn("xo.status === 'box' && xo.call !== 'box' ? ' · ' + (xo.to_word || 'other tyres') + ' quicker now'",
                      self.pit)
        self.assertIn("Word + ' quicker: locked plan ' + (xo.locked_stop_lap != null ? 'stops lap '", self.main)

    def test_the_take_names_the_tyres(self):
        # As said (next_stop.setup.tyres), or with no set-up by the compound's own name ("All New
        # Wets"; the stop's compound_name, else the kind as the plans name it with none: "All New
        # Mediums" for slicks, never "All New Slicks").
        for page in (self.pit, self.main):
            self.assertIn("bits.push('All New ' + kindNoun(t))", page)
            self.assertIn("const KIND_NOUN = { dry: 'Mediums', inter: 'Inters', wet: 'Wets' };", page)
            self.assertNotIn("'All New Slicks'", page)

    def test_the_main_page_shows_the_evidence(self):
        for words in ('id="xo-line"', 'id="xo-why"', "function drawCrossover", "drawCrossover(s.crossover)",
                      "'BOX FOR ' + word.toUpperCase()", "' at the next stop'", "watch: 'Watching'"):
            self.assertIn(words, self.main)

    def _crossover_line(self, xo: dict) -> str:
        """The main page's crossover line in words, as drawCrossover builds it (label, then text).
        Its two patterns are read from the page itself."""
        start = self.main.index("function drawCrossover")
        body = self.main[start:self.main.index("\n}", start)]
        for line in ("let text = xo.text || '', label = status;",
                     "if (xo.status === 'watch' && !locked && WATCH_WORD.test(text)) {",
                     "if (WATCH_LEAD.test(text)) text = text.replace(WATCH_LEAD, ''); else label = '';",
                     "if (label) bits.push(el('span', 'st', label + (text ? ':' : '')));",
                     "if (text) bits.push(document.createTextNode(text));"):
            self.assertIn(line, body)
        found = re.search(r"const WATCH_WORD = /(.+?)/, WATCH_LEAD = /(.+?)/;", self.main)
        self.assertIsNotNone(found)
        watch_word, watch_lead = re.compile(found.group(1)), re.compile(found.group(2))
        label = {"watch": "Watching", "next_stop": "Wets at the next stop", "box": "BOX FOR WETS"}.get(xo["status"], "")
        text = xo.get("text") or ""
        if xo["status"] == "watch" and watch_word.search(text):
            if watch_lead.match(text):
                text = watch_lead.sub("", text, count=1)
            else:
                label = ""
        return (label + (":" if text else "") + " " if label else "") + text

    def test_watching_is_said_once(self):
        # The crossover's watch words begin "Watching: ...": the page's "Watching" label must not
        # come before them as well ("Watching: Watching: #7 on wets").
        cases = {
            "Watching: #7 on wets, 2 sectors so far": "Watching: #7 on wets, 2 sectors so far",
            "Watching: no car in your class on wets yet.": "Watching: no car in your class on wets yet.",
            "Watching: your kind of tyre is not known.": "Watching: your kind of tyre is not known.",
            "No dry lap to compare yet.": "Watching: No dry lap to compare yet.",
            "Wets about 3.1 s a lap quicker (your earlier sessions here). Thin evidence. Watching: #7 on wets, "
            "1 lap so far.": "Wets about 3.1 s a lap quicker (your earlier sessions here). Thin evidence. "
                             "Watching: #7 on wets, 1 lap so far.",
        }
        for text, shown in cases.items():
            self.assertEqual(self._crossover_line({"status": "watch", "text": text}), shown)
        # Other calls keep their label.
        self.assertEqual(self._crossover_line({"status": "next_stop", "text": "Wets 4.2 s a lap quicker"}),
                         "Wets at the next stop: Wets 4.2 s a lap quicker")
        # And every watch line of a simulated shower.
        sim, eng = Simulator(race_minutes=20, seed=3, weather="rain-at:1:0.8"), Engineer(log_dir=None)
        seen = 0
        while sim.t < 8 * 60:
            sim.step(0.5)
            xo = eng.update(sim.snapshot())["crossover"]
            if xo.get("status") == "watch" and xo.get("text"):
                seen += 1
                self.assertLessEqual(self._crossover_line(xo).count("Watching"), 1, xo["text"])
        self.assertGreater(seen, 0)

    def test_every_crossover_field_the_pages_read_is_sent(self):
        sim, eng = Simulator(race_minutes=20, seed=3, weather="rain-at:1:0.8"), Engineer(log_dir=None)
        state = None
        while sim.t < 8 * 60:
            sim.step(0.5)
            state = eng.update(sim.snapshot())
        sent = set(state["crossover"])
        for page in (self.pit, self.main):
            fields = set(re.findall(r"\bxo\.([a-z_]+)\b", page[page.index("<script>"):]))
            self.assertTrue(fields)
            self.assertLessEqual(fields, sent)
        stop_keys = set(state["plans"][0]["stops"][0]) if state["plans"][0]["stops"] else {"compound", "compound_change"}
        self.assertLessEqual({"compound", "compound_change"}, stop_keys)


if __name__ == "__main__":
    unittest.main()
