"""The next-stop summary, the spoken pit calls and the pit page's server side."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer.engineer import Engineer
from race_engineer.pitcalls import (PitCalls, Speaker, StopBox, fuel_text, next_stop, setup, take_words,
                                    tyre_name, tyre_warning_words, tyre_words)
from race_engineer.voice import PiperVoice
from race_engineer.server import App, make_handler
from race_engineer.simulator import Simulator

STOP = {"lap": 10, "in_laps": 3.0, "add_l": 62.4, "energy_to_pct": 100, "new_tyres": True, "est_stop_s": 70}
FILL = "Energy to 100 percent. Fuel, 62 litres. All New Tyres."     # what STOP takes, as said


def make_state(lap=7, frac=0.2, t=100.0, in_pit=False, stop_lap=10, guide=None, tyres=None, finished=False):
    plan = {"id": "A", "key": "long", "name": "Run long", "stop_count": 2, "tyre_risk": False,
            "stops": [dict(STOP, lap=stop_lap), dict(STOP, lap=stop_lap + 20)] if stop_lap else []}
    state = {
        "session": {"elapsed_s": t, "finished": finished},
        "player": {"id": 1, "lap": lap, "in_pit": in_pit},
        "cars": [{"id": 1, "frac": frac}],
        "plans": [plan], "call": {"recommended": "A"}, "guide": guide, "tyres": tyres,
    }
    state["next_stop"] = next_stop(state)
    return state


class NextStopTests(unittest.TestCase):
    def test_follows_the_recommended_plan_when_nothing_is_locked(self):
        n = make_state(lap=7)["next_stop"]
        self.assertEqual((n["source"], n["plan_id"], n["phase"], n["lap"], n["laps_until"]),
                         ("recommended", "A", "run", 10, 3))
        self.assertEqual(n["then"], [30])
        self.assertEqual(make_state(lap=10)["next_stop"]["phase"], "box")
        self.assertEqual(make_state(lap=10, in_pit=True)["next_stop"]["phase"], "pit")
        self.assertEqual(make_state(stop_lap=None)["next_stop"]["phase"], "done")

    def test_a_locked_plan_wins(self):
        guide = {"name": "Pit now", "phase": "box", "stop_lap": 7, "laps_until": 0, "take": STOP,
                 "then": [27], "stop_count": 2, "tyre_risk": False, "warning": None}
        n = make_state(lap=7, guide=guide)["next_stop"]
        self.assertEqual((n["source"], n["plan_name"], n["lap"], n["laps_until"]), ("locked", "Pit now", 7, 0))

    def test_no_plans_means_no_stop_to_show(self):
        state = make_state()
        state["plans"] = []
        self.assertIsNone(next_stop(state)["source"])
        self.assertEqual(next_stop(state)["phase"], "none")         # no burn rate yet: nothing to call

    def test_box_now_when_nothing_is_locked_and_the_car_cannot_do_another_lap(self):
        # With a burn rate and a race length there is always a plan unless the car cannot get
        # round to the pits again. Locked, that was "Box now"; with nothing locked it was silence.
        state = make_state(lap=14, frac=0.01)
        state["plans"] = []
        state["player"].update(fuel_per_lap=3.4, laps_to_finish=40.0, status="short", limiting="energy")
        n = next_stop(state)
        self.assertEqual((n["source"], n["phase"], n["laps_until"]), (None, "box", None))
        self.assertEqual(n["warning"], "Not enough energy to complete another lap.")
        state["next_stop"] = n
        said = []
        calls = PitCalls()
        for i in range(11):
            state["session"]["elapsed_s"] = 100.0 + i * 0.5
            said += calls.update(state)
        self.assertEqual(said, ["Box now. Not enough energy to complete another lap."])
        for change in ({"in_pit": True}, {"finished": True}, {"fuel_per_lap": None}, {"status": "unknown"}):
            other = make_state(lap=14)
            other["plans"] = []
            other["player"].update(fuel_per_lap=3.4, laps_to_finish=40.0, status="short", limiting="energy")
            other["player"].update(change)
            self.assertEqual(next_stop(other)["phase"], "none", change)
        flagged = make_state(lap=14, finished=True)
        flagged["plans"] = []
        flagged["player"].update(fuel_per_lap=3.4, laps_to_finish=0.5, status="short", limiting="fuel")
        self.assertEqual(next_stop(flagged)["phase"], "none")      # the last lap under the flag: finish it


class SavingPlanTests(unittest.TestCase):
    def test_a_plan_that_needs_fuel_saved_says_how_much(self):
        # "Save to cut a stop" has no stop in it, but it is not "no stop needed": the driver
        # has to use less every lap, and the page needs the figure to say so.
        state = make_state(stop_lap=None)
        self.assertIsNone(state["next_stop"]["save"])
        state["plans"][0].update(save_pct=7.0)
        state["player"]["fuel_per_lap"] = 2.9
        n = next_stop(state)
        self.assertEqual((n["phase"], n["save"]), ("done", {"fuel_target": 2.7, "still_to_find_pct": 7.0}))
        guide = {"name": "Save to cut a stop", "phase": "done", "stop_lap": None, "laps_until": None, "take": None,
                 "then": [], "stop_count": 0, "tyre_risk": False, "warning": None,
                 "save": {"fuel_target": 2.7, "energy_target": None, "still_to_find_pct": 4.5}}
        locked = make_state(stop_lap=None, guide=guide)["next_stop"]
        self.assertEqual(locked["save"], {"fuel_target": 2.7, "still_to_find_pct": 4.5})


class PitCallTests(unittest.TestCase):
    def run_calls(self, calls, **kw):
        """Feed the same situation for five seconds of session time; return everything said."""
        said, start = [], kw.pop("t", 100.0)
        for i in range(11):
            said += calls.update(make_state(t=start + i * 0.5, **kw))
        return said

    def test_counts_down_to_the_stop_and_says_each_thing_once(self):
        calls = PitCalls()
        self.assertEqual(self.run_calls(calls, lap=4, t=0), [])                       # 6 laps to go: quiet
        # Each countdown call says the whole set-up: the fuel, then the tyres.
        self.assertEqual(self.run_calls(calls, lap=5, t=50), ["Box in 5 laps. " + FILL])
        self.assertEqual(self.run_calls(calls, lap=6, t=80), [])                      # 4 to go: quiet
        self.assertEqual(self.run_calls(calls, lap=7, t=100), ["Box in 3 laps. " + FILL])
        self.assertEqual(self.run_calls(calls, lap=7, t=110), [])                     # not repeated
        self.assertEqual(self.run_calls(calls, lap=8, t=200), [])                     # 2 to go: quiet
        self.assertEqual(self.run_calls(calls, lap=9, t=300), ["Box next lap. " + FILL])
        self.assertEqual(self.run_calls(calls, lap=10, frac=0.1, t=400), ["Box this lap. " + FILL])
        self.assertEqual(self.run_calls(calls, lap=10, frac=0.8, t=450), ["Box, box. Box this lap."])
        self.assertEqual(self.run_calls(calls, lap=10, frac=0.99, in_pit=True, t=470), [])

    def test_a_missed_stop_is_called_again_next_lap(self):
        calls = PitCalls()
        self.run_calls(calls, lap=10, frac=0.1, t=400)
        said = self.run_calls(calls, lap=11, frac=0.1, stop_lap=11, t=520)
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("Box this lap."))

    def test_the_countdown_starts_again_after_a_stop(self):
        calls = PitCalls()
        self.assertEqual(self.run_calls(calls, lap=7, t=100), ["Box in 3 laps. " + FILL])
        self.run_calls(calls, lap=10, frac=0.99, in_pit=True, t=400)
        self.assertEqual(self.run_calls(calls, lap=27, stop_lap=30, t=2000), ["Box in 3 laps. " + FILL])

    def test_a_stop_that_moves_is_counted_down_again(self):
        # "Box next lap." for lap 10, then the stop moves to lap 11 at the line: on lap 10 the box
        # call is not due, and "Box next lap." for lap 11 is said, not left out as said already.
        calls = PitCalls()
        self.assertEqual(self.run_calls(calls, lap=9, t=300), ["Box next lap. " + FILL])
        self.assertEqual(self.run_calls(calls, lap=10, stop_lap=11, t=400), ["Box next lap. " + FILL])
        self.assertEqual(self.run_calls(calls, lap=11, stop_lap=11, frac=0.1, t=500), ["Box this lap. " + FILL])

    def run_with_box(self, calls, box, **kw):
        """As run_calls, with Main's stop box in the state as the Engineer puts it there."""
        said, start = [], kw.pop("t", 100.0)
        for i in range(11):
            state = make_state(t=start + i * 0.5, **kw)
            state["next_stop"]["countdown"] = box.update(state)
            said += calls.update(state)
        return said

    def test_a_car_that_comes_in_a_lap_early_is_told_the_set_up_in_the_pit_lane(self):
        # The practice data run: "Box next lap." and the car came in at the next pit entry, a lap
        # before the stop planned, so "Box this lap." with the fill was never said. Now the set-up
        # is said as the car comes in, once.
        calls, box = PitCalls(), StopBox()
        self.assertEqual(self.run_with_box(calls, box, lap=9, t=300), ["Box next lap. " + FILL])
        self.assertEqual(self.run_with_box(calls, box, lap=9, frac=0.97, in_pit=True, t=400), ["In the pits. " + FILL])
        self.assertEqual(self.run_with_box(calls, box, lap=10, frac=0.02, in_pit=True, t=420), [])
        # Called on its lap: nothing more in the pit lane.
        calls, box = PitCalls(), StopBox()
        self.run_with_box(calls, box, lap=9, t=300)
        self.assertEqual(self.run_with_box(calls, box, lap=10, frac=0.1, t=400), ["Box this lap. " + FILL])
        self.assertEqual(self.run_with_box(calls, box, lap=10, frac=0.97, in_pit=True, t=500), [])
        # In with the stop 3 laps away (not following the countdown): nothing said in the pit lane.
        calls, box = PitCalls(), StopBox()
        self.run_with_box(calls, box, lap=7, t=100)
        self.assertEqual(self.run_with_box(calls, box, lap=7, frac=0.97, in_pit=True, t=200), [])

    def test_a_plan_that_flickers_says_nothing(self):
        calls, said = PitCalls(), []
        for i in range(40):                       # the stop lap jumps between two laps every half second
            said += calls.update(make_state(lap=7, stop_lap=10 if i % 2 else 11, t=100 + i * 0.5))
        self.assertEqual(said, [])

    def test_box_now_when_the_locked_plan_cannot_do_another_lap(self):
        guide = {"name": "Run long", "phase": "box", "stop_lap": None, "laps_until": None, "take": None,
                 "then": [], "stop_count": 0, "tyre_risk": None,
                 "warning": "Not enough fuel to complete another lap."}
        said = self.run_calls(PitCalls(), lap=12, guide=guide)
        self.assertEqual(said, ["Box now. Not enough fuel to complete another lap."])

    def test_tyre_warning_once_per_set(self):
        tyres = {"laps_left": 1.6, "worst_wheel": "RL", "sets_used": 1}
        calls = PitCalls()
        self.assertEqual(self.run_calls(calls, lap=3, stop_lap=12, tyres=tyres, t=50),
                         ["Tyre warning. The rear left is nearly at the wear limit."])
        self.assertEqual(self.run_calls(calls, lap=4, stop_lap=12, tyres=tyres, t=150), [])
        fresh = dict(tyres, laps_left=40.0, sets_used=2)
        self.assertEqual(self.run_calls(calls, lap=5, stop_lap=12, tyres=fresh, t=250), [])
        # Not said when the stop this lap already fits new tyres.
        self.assertFalse(any("Tyre warning" in s for s in
                             self.run_calls(PitCalls(), lap=10, tyres=tyres, t=400)))

    def test_the_tyre_warning_says_the_tread_as_percent_left(self):
        # The tread as the game shows it: % left, a new tyre 100. Never "worn", and below the limit
        # never rounded up to it (24.6 is "24", not "25").
        tyres = {"laps_left": 1.6, "worst_wheel": "RL", "sets_used": 1, "tread_pct": [61.0, 58.2, 27.4, 40.0],
                 "threshold_pct": 25.0}
        said = self.run_calls(PitCalls(), lap=3, stop_lap=12, tyres=tyres, t=50)
        self.assertEqual(said, ["Tyre warning. The rear left is down to 27 percent left, the limit is 25."])
        self.assertEqual(tyre_warning_words(dict(tyres, tread_pct=[61.0, 58.2, 24.6, 40.0])),
                         "Tyre warning. The rear left is down to 24 percent left, the limit is 25.")
        self.assertEqual(tyre_warning_words({"worst_wheel": "FL", "threshold_pct": 25.0}),
                         "Tyre warning. The front left is nearly at the limit, 25 percent left.")
        self.assertEqual(tyre_warning_words({"worst_wheel": "FR"}), "Tyre warning. The front right is nearly at the wear limit.")
        self.assertEqual(tyre_warning_words(None), "Tyre warning. The one tyre is nearly at the wear limit.")
        for words in said + [tyre_warning_words(dict(tyres, tread_pct=[t] * 4)) for t in (0.0, 12.5, 26.0, 99.9)]:
            self.assertNotIn("worn", words)

    def test_a_failed_tyre_is_called_once(self):
        tyres = {"laps_left": None, "worst_wheel": None, "sets_used": 1, "failed": ["FL"]}
        calls = PitCalls()
        self.assertEqual(self.run_calls(calls, lap=7, tyres=tyres, t=50)[-1],
                         "The front left tyre has failed. Box this lap.")
        self.assertFalse(any("failed" in s for s in self.run_calls(calls, lap=7, tyres=tyres, t=60)))

    def test_two_failed_tyres_are_called_in_the_plural(self):
        tyres = {"laps_left": None, "worst_wheel": None, "sets_used": 1, "failed": ["FL", "FR"]}
        self.assertEqual(self.run_calls(PitCalls(), lap=7, tyres=tyres, t=50)[-1],
                         "The front left and front right tyres have failed. Box this lap.")

    def test_quiet_once_the_car_itself_has_finished(self):
        # The car is home though the session's own flag has not caught up: nothing left to call.
        calls, said = PitCalls(), []
        for i in range(11):
            state = make_state(lap=10, t=100.0 + i * 0.5)
            state["player"]["finished"] = True
            said += calls.update(state)
        self.assertEqual(said, [])

    def test_quiet_when_finished_or_in_the_pits(self):
        self.assertEqual(self.run_calls(PitCalls(), lap=10, finished=True), [])
        self.assertEqual(self.run_calls(PitCalls(), lap=10, in_pit=True), [])

    def test_take_words(self):
        self.assertEqual(take_words({"add_l": 0.0, "energy_to_pct": None, "new_tyres": False}),
                         "No fuel. Keep These Tyres.")
        self.assertEqual(take_words(None), "")

    def test_the_set_up_is_said_in_the_games_order_energy_laps_ratio_litres_then_tyres(self):
        lmu = {"lap": 15, "add_l": 62.8, "energy_to_pct": 100, "new_tyres": True, "fuel_ratio": 0.82,
               "fuel_after_l": 82.0, "energy_laps": 29.8, "compound": None, "compound_name": None,
               "compound_change": False}
        self.assertEqual(take_words(lmu, "Medium"),
                         "Energy to 100 percent, 30 laps. Fuel ratio 0.82. 82 litres. All New Mediums.")
        self.assertEqual(fuel_text(lmu), "Energy 100% · Ratio 0.82 · 82 L")
        # No energy laps known: no laps; no compound name from the game: "All New Tyres".
        self.assertEqual(take_words(dict(lmu, energy_laps=None)),
                         "Energy to 100 percent. Fuel ratio 0.82. 82 litres. All New Tyres.")
        # A car with no fuel ratio in its menu (a fuel item): the energy, then the litres to add.
        no_ratio = dict(lmu, fuel_ratio=None, fuel_after_l=None, energy_laps=None, add_l=45.2, energy_to_pct=85)
        self.assertEqual(take_words(no_ratio, "Medium"), "Energy to 85 percent. Fuel, 45 litres. All New Mediums.")
        self.assertEqual(fuel_text(no_ratio), "Energy 85% · Fuel +45 L")
        # A litres car: litres, then tyres.
        litres = {"add_l": 45.2, "new_tyres": True}
        self.assertEqual(take_words(litres, "Hard"), "Fuel, 45 litres. All New Hards.")
        self.assertEqual(fuel_text(litres), "Fuel +45 L")
        self.assertEqual(fuel_text({"add_l": 0.2}), "No fuel")
        self.assertEqual(fuel_text({"add_l": 60.0, "full_tank": True}), "Fuel: full tank")
        self.assertEqual(setup(lmu, "Medium"), {"fuel": "Energy 100% · Ratio 0.82 · 82 L", "tyres": "All New Mediums",
                                                "words": take_words(lmu, "Medium")})
        self.assertIsNone(setup(None))

    def test_the_tyres_in_the_users_words(self):
        four = {"new_tyres": True}
        self.assertEqual(tyre_words(four, "Medium"), "All New Mediums")
        self.assertEqual(tyre_words(four, "Wet"), "All New Wets")
        self.assertEqual(tyre_words(four), "All New Tyres")
        self.assertEqual(tyre_words({"new_tyres": False}, "Medium"), "Keep These Tyres")
        self.assertEqual(tyre_words({"add_l": 3.0}), "")
        # A change of compound: by the name the game gives it, else by its kind.
        self.assertEqual(tyre_words({"new_tyres": True, "compound": "wet", "compound_change": True,
                                     "compound_name": "Wet"}, "Medium"), "All New Wets")
        self.assertEqual(tyre_words({"new_tyres": True, "compound": "wet", "compound_change": True}, "Medium"),
                         "All New Wets")
        # Only some corners (Ask Bernie's plan from Claude).
        some = lambda *c: tyre_words({"new_tyres": True, "corners": list(c)}, "Medium")   # noqa: E731
        self.assertEqual(some("FL", "FR"), "Front Mediums. Keep Rears")
        self.assertEqual(some("RR", "RL"), "Rear Mediums. Keep Fronts")
        self.assertEqual(some("FL", "RL"), "Left Mediums. Keep Rights")
        self.assertEqual(some("FR", "RR"), "Right Mediums. Keep Lefts")
        for c, name in (("FL", "Front Left"), ("FR", "Front Right"), ("RL", "Rear Left"), ("RR", "Rear Right")):
            self.assertEqual(some(c), "Just " + name)
        self.assertEqual(some("RL", "FR", "FL"), "Front Left, Front Right and Rear Left Mediums. Keep Rear Right")
        self.assertEqual(take_words({"add_l": 10.0, "new_tyres": True, "corners": ["FL", "FR"]}, "Medium"),
                         "Fuel, 10 litres. Front Mediums. Keep Rears.")

    def test_the_tyres_are_named_only_by_a_compound_the_car_has(self):
        def name(player, available=None):
            return tyre_name({"compounds": {"player": {"name": player}, "available": available}})
        self.assertEqual(name("Medium", ["Medium", "Wet"]), "Medium")
        self.assertEqual(name("Medium "), "Medium")
        self.assertIsNone(name("Soft", ["Medium", "Wet"]))          # a compound the car does not have
        self.assertIsNone(name("Medium / Wet"))                      # mixed front and rear
        self.assertIsNone(name(None))
        self.assertIsNone(tyre_name({}))

    def test_the_stop_box_counts_down_from_5_laps_and_stays_until_the_pit_exit(self):
        box = StopBox()

        def card(**kw):
            state = make_state(**kw)
            state["compounds"] = {"player": {"name": "Medium"}, "available": ["Medium", "Wet"]}
            return box.update(state)
        self.assertIsNone(card(lap=4))                               # 6 laps to go: no box
        heads = [card(lap=n)["head"] for n in range(5, 11)]
        self.assertEqual(heads, ["BOX IN 5 LAPS", "BOX IN 4 LAPS", "BOX IN 3 LAPS", "BOX IN 2 LAPS",
                                 "BOX NEXT LAP", "BOX THIS LAP"])
        got = card(lap=10, frac=0.99, in_pit=True)
        self.assertEqual((got["head"], got["laps_until"], got["stop_lap"], got["came_in_from"]),
                         ("IN THE PITS", None, 10, 0))
        self.assertEqual((got["fuel"], got["tyres"]), ("Energy 100% · Fuel +62 L", "All New Mediums"))
        self.assertEqual(got["words"], "In the pits. Energy to 100 percent. Fuel, 62 litres. All New Mediums.")
        self.assertIsNotNone(card(lap=11, frac=0.01, in_pit=True))   # the line in the pit lane: still in
        self.assertIsNone(card(lap=11, frac=0.05, stop_lap=30))      # out of the pits: gone
        self.assertIsNone(card(lap=11, frac=0.05, in_pit=True, stop_lap=30))   # in with no stop counted down
        self.assertIsNone(card(lap=10, finished=True))

    def test_spoken_litres_round_as_the_pit_screen_shows_them(self):
        # The pit screen rounds with toFixed(0), halves up; the voice said "Fuel, 0 litres." for half a litre.
        for add_l, words in ((62.4, "Fuel, 62 litres."), (2.5, "Fuel, 3 litres."), (3.5, "Fuel, 4 litres."),
                             (0.5, "Fuel, 1 litre."), (1.4, "Fuel, 1 litre."), (0.49, "No fuel."), (0.0, "No fuel.")):
            self.assertEqual(take_words({"add_l": add_l}), words, add_l)

    def test_no_tyre_warning_when_the_race_ends_before_the_tyres_reach_the_limit(self):
        worn = {"laps_left": 1.6, "worst_wheel": "RL", "sets_used": 1}

        def said_with(to_finish, tyres=worn):
            calls, said = PitCalls(), []
            for i in range(11):
                state = make_state(lap=20, stop_lap=None, tyres=tyres, t=100.0 + i * 0.5)
                state["player"]["laps_to_finish"] = to_finish
                said += calls.update(state)
            return said

        warning = ["Tyre warning. The rear left is nearly at the wear limit."]
        self.assertEqual(said_with(0.8), [])                # the final lap: the tyres last it
        self.assertEqual(said_with(1.5), [])
        self.assertEqual(said_with(3.0), warning)
        self.assertEqual(said_with(None), warning)          # race length not known: warn as before
        failed = {"laps_left": None, "worst_wheel": None, "sets_used": 1, "failed": ["FL"]}
        self.assertEqual(said_with(0.5, failed), ["The front left tyre has failed. Box this lap."])

    def test_the_tyre_warning_goes_by_the_likely_race_length(self):
        # The count the fuel goes by is held a lap long while the extra lap could be; the warning
        # goes by the race as it most likely is (racelength's plain forecast).
        worn = {"laps_left": 1.6, "worst_wheel": "RL", "sets_used": 1}

        def said_with(held, likely):
            calls, said = PitCalls(), []
            for i in range(11):
                state = make_state(lap=31, stop_lap=None, tyres=worn, t=100.0 + i * 0.5)
                state["player"].update(laps_to_finish=held, laps_to_finish_likely=likely)
                said += calls.update(state)
            return said

        self.assertEqual(said_with(2.4, 1.4), [])
        self.assertEqual(said_with(2.4, 2.4), ["Tyre warning. The rear left is nearly at the wear limit."])
        self.assertEqual(said_with(2.4, None), ["Tyre warning. The rear left is nearly at the wear limit."])

    def test_no_tyre_warning_when_the_stop_that_changes_the_tyre_comes_first(self):
        # 1.6 laps to the wear limit; the stop at the end of lap 10, its pit entry at 0.95 of the lap.
        worn = {"laps_left": 1.6, "worst_wheel": "RL", "sets_used": 1}
        warning = ["Tyre warning. The rear left is nearly at the wear limit."]

        def said_with(frac, **take):
            calls, said = PitCalls(), []
            for i in range(11):
                state = make_state(lap=9, frac=frac, stop_lap=10, tyres=worn, t=100.0 + i * 0.5)
                state["plans"][0]["stops"][0].update(take)
                state["next_stop"] = next_stop(state)
                said += calls.update(state)
            return [w for w in said if w.startswith("Tyre warning")]

        self.assertEqual(said_with(0.5), [])                     # 1.45 laps to the pit entry: new tyres first
        self.assertEqual(said_with(0.2), warning)                  # 1.75 laps: the limit comes first
        self.assertEqual(said_with(0.5, new_tyres=False), warning)  # the stop keeps the tyres
        self.assertEqual(said_with(0.5, corners=["RL", "RR"]), [])  # "Rear ... Keep Fronts.": that wheel is new
        self.assertEqual(said_with(0.5, corners=["FL", "FR"]), warning)    # the worn rear left is kept
        self.assertEqual(said_with(0.5, new_tyres=False, compound="dry", compound_change=True), [])


class FakeWindows:
    """Stands in for the Windows voice's player: never started, never heard."""
    available = True

    def set_speed(self, speed):
        self.speed = speed

    def close(self):
        pass


class QuietSpeaker(Speaker):
    """A Speaker whose voice is a list, so the tests never make a sound."""

    def __init__(self, on=True, **kw):
        super().__init__(on=on, windows=FakeWindows(), piper=PiperVoice(None), **kw)
        self.lines = []

    def _say_windows(self, line):
        self.lines.append(line)


class SpeakerTests(unittest.TestCase):
    def test_only_plain_words_reach_the_helper(self):
        sp = QuietSpeaker()
        self.assertTrue(sp.say('Box this lap"; Remove-Item C:\\ $(x) `y`\nFuel, 62 litres.'))
        self.assertEqual([l.text for l in sp.lines], ["Box this lap Remove-Item C: x y Fuel, sixty-two litres."])
        self.assertEqual(sp.last, "Box this lap Remove-Item C: x y Fuel, 62 litres.")   # as the screen shows it

    def test_off_means_silent_but_remembered(self):
        sp = QuietSpeaker(on=False)
        self.assertFalse(sp.say("Box in 3 laps."))
        self.assertEqual(sp.lines, [])
        self.assertEqual({k: sp.status()[k] for k in ("on", "available", "last")},
                         {"on": False, "available": True, "last": "Box in 3 laps."})
        self.assertTrue(sp.say("Voice check.", even_if_off=True))

class PitPageTests(unittest.TestCase):
    def setUp(self):
        self.app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False)
        self.app.speaker = QuietSpeaker(on=False)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.app))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def post(self, path, body):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    def test_pit_page_is_served(self):
        with urllib.request.urlopen(self.base + "/pit", timeout=5) as resp:
            page = resp.read().decode()
        self.assertIn("Pit strategy", page)
        self.assertIn("/api/voice", page)

    def test_voice_can_be_switched_and_tested_from_the_page(self):
        self.assertEqual(self.post("/api/voice", {"on": True})[1]["on"], True)
        self.assertTrue(self.app.speaker.on)
        self.assertEqual(self.post("/api/voice", {"on": False})[1]["on"], False)
        status, _ = self.post("/api/voice", {"test": True})                # the test speaks even when off
        self.assertEqual(status, 200)
        self.assertEqual(len(self.app.speaker.lines), 1)
        self.assertEqual(self.post("/api/voice", {"on": "yes"})[0], 400)
        self.assertEqual(self.post("/api/select", {"id": "Z"})[0], 400)     # the plan lock still checks its input


class _EndLoop(BaseException):
    """Ends App.run_forever in a test (it only catches Exception)."""


class ErrorInTheLoopTests(unittest.TestCase):
    def test_an_error_marks_the_served_state_and_is_printed_once(self):
        # The screens used to stay on the last good state, with nothing to say it had stopped
        # moving, and the error was written nowhere.
        sim = Simulator(race_minutes=30, seed=3)
        seen = {}

        class Source:
            n = 0

            def poll(self):
                self.n += 1
                if 6 <= self.n <= 8:
                    raise RuntimeError("bad read")
                if self.n == 9:
                    seen["during"] = json.loads(app.state_json)
                if self.n == 10:
                    raise _EndLoop
                sim.step(2.0)
                return sim.snapshot()

            def track_outline(self):
                return sim.track_outline()

        err = io.StringIO()
        app = App(Source, log_dir=None, use_claude=False, hz=1000.0)
        app.speaker = QuietSpeaker(on=False)
        with contextlib.redirect_stderr(err):
            with self.assertRaises(_EndLoop):
                app.run_forever()
        during = seen["during"]
        self.assertEqual(during["error"], "RuntimeError: bad read")
        self.assertIn("session", during)                              # the last good state is still there
        self.assertEqual(err.getvalue().count("RuntimeError: bad read"), 1)
        self.assertNotIn("error", json.loads(app.state_json))         # gone with the next good update
        self.assertIsNone(app.error)

    def test_an_error_on_the_first_poll_does_not_stop_the_app(self):
        # It was raised out of App(), so the app stopped before the web server started.
        sim = Simulator(race_minutes=30, seed=3)
        seen = {}

        class Source:
            n = 0

            def poll(self):
                self.n += 1
                if self.n == 1:
                    raise RuntimeError("bad first read")
                if self.n == 4:
                    seen["later"] = json.loads(app.state_json)
                    raise _EndLoop
                sim.step(2.0)
                return sim.snapshot()

            def track_outline(self):
                return sim.track_outline()

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            app = App(Source, log_dir=None, use_claude=False, hz=1000.0)
            first = json.loads(app.state_json)
            app.speaker = QuietSpeaker(on=False)
            with self.assertRaises(_EndLoop):
                app.run_forever()
        self.assertEqual(first["error"], "RuntimeError: bad first read")
        self.assertEqual(err.getvalue().count("RuntimeError: bad first read"), 1)
        self.assertIn("session", seen["later"])                      # the loop took over once polls worked
        self.assertNotIn("error", seen["later"])
        self.assertIsNone(app.error)
        self.assertTrue(json.loads(app.track_json)["outline"])       # and the map came with it


class SessionChangeTests(unittest.TestCase):
    def test_a_new_session_clears_the_last_call_but_keeps_the_voice_setting(self):
        sim = Simulator(race_minutes=30, seed=3)
        seen = {}

        class Source:
            n = 0
            session_id = 1

            def poll(self):
                self.n += 1
                if self.n == 3:
                    app.speaker.say("Box this lap.")
                    seen["before"] = app.speaker.status()
                    self.session_id = 2                              # the game loaded another session
                if self.n == 4:
                    seen["after"] = app.speaker.status()
                    raise _EndLoop
                sim.step(2.0)
                return sim.snapshot()

            def track_outline(self):
                return sim.track_outline()

        # The radio's calls off: its "Tyres are cold." on the new session's first update would be the last call.
        app = App(Source, log_dir=None, use_claude=False, hz=1000.0,
                  radio_calls={k: False for k in ("lap", "tyre", "temp", "out", "pace", "close")})
        app.speaker = QuietSpeaker(on=True)
        with self.assertRaises(_EndLoop):
            app.run_forever()
        self.assertEqual(seen["before"]["last"], "Box this lap.")
        self.assertEqual({k: seen["after"][k] for k in ("on", "available", "last")},
                         {"on": True, "available": True, "last": None})


class WholeRaceTests(unittest.TestCase):
    def test_every_stop_in_a_simulated_race_is_called_before_it_happens(self):
        sim = Simulator(race_minutes=60, seed=5)
        eng, calls = Engineer(log_dir=None, tyre_sets=4), PitCalls()
        said, pitted_on, was_in_pit = [], [], False
        while not sim.finished:
            sim.step(0.5)
            state = eng.update(sim.snapshot())
            sim.follow(eng.orders)
            p = state["player"]
            if p["lap"] >= 3 and state["guide"] is None and state["plans"]:
                eng.select_plan(state["plans"][0]["id"])           # the driver locks the first plan
            said += [(p["lap"], words) for words in calls.update(state)]
            if p["in_pit"] and not was_in_pit:
                pitted_on.append(p["lap"])
            was_in_pit = p["in_pit"]
        self.assertTrue(pitted_on)
        boxed_on = [lap for lap, words in said if words.startswith("Box this lap.")]
        self.assertEqual(boxed_on, pitted_on)                      # one call per stop, on the lap of the stop
        for lap in pitted_on:
            self.assertIn((lap, "Box, box. Box this lap."), said)
            # The countdown before it, each call with the set-up the box call says.
            box = next(w for l, w in said if l == lap and w.startswith("Box this lap."))
            tyres = "All New Mediums." if box.endswith("All New Mediums.") else "Keep These Tyres."
            self.assertTrue(box.startswith("Box this lap. Energy to ") and box.endswith(tyres), box)
            for head, back in (("Box next lap.", 1), ("Box in 3 laps.", 3), ("Box in 5 laps.", 5)):
                self.assertTrue(any(l == lap - back and w.startswith(head + " Energy to ") and w.endswith(tyres)
                                    for l, w in said), (head, lap))
        # The pit calls do not chatter: per stop, "Box in 5 laps.", "Box in 3 laps.", "Box next lap.",
        # "Box this lap.", "Box, box." and the two "Rejoin P_" calls (one lap and half a lap before the
        # pit entry). (The gap and sector calls are counted in GapAndSectorRaceTests; a local yellow
        # ahead, "Yellow in sector two.", is news and no pit call: test_yellows.py; nor is a stopped or slow
        # car ahead, "Stopped car ahead.": test_hazards.py.)
        pit_calls = [w for _, w in said if not w.startswith(("Gap ", "Fastest sector", "Yellow in ", "Stopped car",
                                                             "Slow car"))]
        self.assertLessEqual(len(pit_calls), 7 * len(pitted_on))


if __name__ == "__main__":
    unittest.main()
