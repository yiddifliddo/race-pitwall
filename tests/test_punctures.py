"""Punctures (punctures.py) and what the app does with one: the call, the screens and the stop.

No game, no server, no sound: the watch is fed made-up pressures and flat flags, and the Engineer
made-up snapshots.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from race_engineer import punctures
from race_engineer.engineer import Engineer
from race_engineer.model import CarSnap, Snapshot
from race_engineer.pitcalls import PitCalls, next_stop
from race_engineer.punctures import PunctureWatch
from race_engineer.tyres import TyreTracker

WEB = Path(__file__).resolve().parent.parent / "race_engineer" / "web"
TREAD = [90.0, 90.0, 92.0, 92.0]


def feed(watch, seconds, pressures, *, start=0.0, step=0.5, in_pit=False, flat=None, tread=TREAD):
    """Feed the watch `pressures(t)` (four kPa) every `step` seconds for `seconds`; the corners down at the end."""
    out, t = [], start
    while t < start + seconds:
        out = watch.update(t, in_pit, flat, pressures(t), tread)
        t += step
    return out


def warm(t):
    """A set warming up from cold out of the pits: fronts faster and hotter than rears, then steady."""
    k = min(1.0, t / 120.0)
    return [150 + 45 * k, 150 + 43 * k, 148 + 30 * k, 148 + 31 * k]


class FlatFlagTests(unittest.TestCase):
    def test_the_flat_flag_is_a_puncture_at_once(self):
        w = PunctureWatch()
        self.assertEqual(w.update(10.0, False, [False] * 4, [180, 181, 175, 176], TREAD), [])
        self.assertEqual(w.update(10.1, False, [False, False, True, False], [180, 181, 175, 176], TREAD), ["RL"])
        self.assertEqual(w.state()["by"], {"RL": "flat"})
        self.assertEqual(w.state()["pressure_kpa"], [180.0, 181.0, 175.0, 176.0])

    def test_never_in_the_pits_nor_before_the_car_has_left_them(self):
        w = PunctureWatch()
        flat = [True, False, False, False]
        self.assertEqual(feed(w, 30, lambda t: [150, 150, 148, 148], in_pit=True, flat=flat), [])
        self.assertEqual(w.update(31.0, False, flat, [150, 150, 148, 148], TREAD), ["FL"])   # out on the track

    def test_flags_given_as_numbers_and_nothing_given(self):
        w = PunctureWatch()
        self.assertEqual(w.update(1.0, False, [0, 1, 0, 0], None, None), ["FR"])
        self.assertEqual(PunctureWatch().update(1.0, False, None, None, None), [])
        self.assertEqual(PunctureWatch().update(1.0, False, "nonsense", [1, 2], [1]), [])


class PressureTests(unittest.TestCase):
    def test_a_slow_loss_is_found_once_it_is_well_below_the_others(self):
        w = PunctureWatch()
        self.assertEqual(feed(w, 200, warm), [])                       # warmed up: nothing
        leak = lambda t: [p - (max(0.0, t - 200) * 0.5 if i == 1 else 0.0) for i, p in enumerate(warm(t))]
        # 0.5 kPa a second off the front right: 25 kPa down after 50 s is not enough ...
        self.assertEqual(feed(w, 50, leak, start=200), [])
        # ... 30 kPa down (60 s) and held for CONFIRM_S is.
        self.assertEqual(feed(w, 10, leak, start=250), [])
        self.assertEqual(feed(w, punctures.CONFIRM_S + 1.0, leak, start=260), ["FR"])
        self.assertEqual(w.state()["by"], {"FR": "pressure"})

    def test_a_loss_has_to_hold_before_it_counts(self):
        w = PunctureWatch()
        feed(w, 200, warm)
        blip = lambda t: [p - (60.0 if i == 0 and t < 201.0 else 0.0) for i, p in enumerate(warm(t))]
        self.assertEqual(feed(w, 10, blip, start=200), [])            # one second of a bad reading

    def test_no_air_at_all_is_a_puncture(self):
        w = PunctureWatch()
        self.assertEqual(feed(w, 3, lambda t: [182, 183, 12, 176]), ["RL"])

    def test_the_normal_heat_up_gives_no_call(self):
        w = PunctureWatch()
        self.assertEqual(feed(w, 600, warm), [])
        # A slow lap and rain: all four cool together, the fronts (the hotter) a little more.
        cool = lambda t: [p - min(25.0, (t - 600) * 0.2) * (1.0 if i < 2 else 0.6) for i, p in enumerate(warm(t))]
        self.assertEqual(feed(w, 300, cool, start=600), [])
        # A lock-up heats the front left 15 kPa for a while, and it falls back.
        lock = lambda t: [p + (15.0 if i == 0 and 920 <= t < 940 else 0.0) for i, p in enumerate(warm(t))]
        self.assertEqual(feed(w, 60, lock, start=900), [])

    def test_a_big_lock_up_spike_on_a_front_is_not_a_loss(self):
        # A front heated 40 kPa for 20 s and back: lost 40 from its own highest, more than any other
        # tyre by far, but it is never the lowest of the four (the rears run cooler): no call.
        w = PunctureWatch()
        feed(w, 200, warm)
        lock = lambda t: [p + (40.0 if i == 0 and 220 <= t < 240 else 0.0) for i, p in enumerate(warm(t))]
        self.assertEqual(feed(w, 120, lock, start=200), [])

    def test_two_tyres_drifting_down_together_are_not_a_puncture(self):
        w = PunctureWatch()
        feed(w, 200, warm)
        both = lambda t: [p - (min(40.0, (t - 200) * 0.5) if i < 2 else 0.0) for i, p in enumerate(warm(t))]
        self.assertEqual(feed(w, 120, both, start=200), [])

    def test_figures_that_are_no_pressure_are_never_read(self):
        for figures in ([0, 0, 0, 0], [26.0, 25.5, 24.0, 25.0], [170.0] * 4, [180, float("nan"), 170, 170],
                        [True, 180, 170, 170]):
            self.assertEqual(feed(PunctureWatch(), 5, lambda t, f=figures: f), [], figures)

    def test_new_cold_tyres_after_a_stop_are_not_a_loss(self):
        w = PunctureWatch()
        feed(w, 200, warm)
        feed(w, 30, lambda t: [150, 150, 190, 190], start=200, in_pit=True)     # new fronts, hot rears kept
        self.assertEqual(feed(w, 200, lambda t: [150 + min(40, (t - 230) * 0.4), 150 + min(40, (t - 230) * 0.4),
                                                 190 - min(8, (t - 230) * 0.1), 190 - min(8, (t - 230) * 0.1)],
                              start=230), [])


class ClearedTests(unittest.TestCase):
    def down(self):
        w = PunctureWatch()
        feed(w, 200, warm)
        feed(w, 5, lambda t: [195, 193, 15, 179], start=200)
        self.assertEqual(w.punctured, ["RL"])
        return w

    def test_cleared_once_the_tyre_is_changed(self):
        w = self.down()
        # Into the pits on it: still down until the new tyre is on.
        self.assertEqual(feed(w, 10, lambda t: [190, 190, 14, 178], start=205, in_pit=True), ["RL"])
        new = [90.0, 90.0, 100.0, 92.0]
        self.assertEqual(feed(w, 10, lambda t: [190, 190, 140, 178], start=215, in_pit=True, tread=new), [])
        # Out again: the new cold tyre warms up; nothing more.
        self.assertEqual(feed(w, 100, lambda t: [190, 190, 140 + min(35, t - 225), 178], start=225, tread=new), [])

    def test_cleared_by_the_air_coming_back_when_the_tread_says_nothing(self):
        w = self.down()
        self.assertEqual(feed(w, 10, lambda t: [190, 190, 140, 178], start=205, in_pit=True), [])

    def test_not_cleared_by_the_pit_lane_alone_nor_out_on_the_track(self):
        w = self.down()
        feed(w, 10, lambda t: [190, 190, 14, 178], start=205, in_pit=True)
        self.assertEqual(feed(w, 30, lambda t: [190, 190, 40, 178], start=215), ["RL"])
        flagged = PunctureWatch()
        flagged.update(1.0, False, [True, False, False, False], [180, 181, 175, 176], TREAD)
        self.assertEqual(feed(flagged, 10, lambda t: [180, 181, 175, 176], start=2, in_pit=True,
                              flat=[True, False, False, False]), ["FL"])
        self.assertEqual(feed(flagged, 3, lambda t: [150, 181, 175, 176], start=12, in_pit=True,
                              flat=[False] * 4), [])

    def test_a_new_tyre_anywhere_clears_it(self):
        w = self.down()
        self.assertEqual(w.update(206.0, False, None, [190, 190, 150, 178], [90.0, 90.0, 100.0, 92.0]), [])


def stop(lap, **kw):
    return dict({"lap": lap, "add_l": 40.0, "energy_to_pct": None, "new_tyres": False, "est_stop_s": 60}, **kw)


def make_state(lap=7, in_pit=False, punctured=(), next_lap=20, take=None):
    plan = {"id": "A", "key": "long", "name": "Run long", "stop_count": 1, "tyre_risk": False,
            "stops": [take or stop(next_lap)]}
    state = {"session": {"elapsed_s": 100.0, "finished": False, "race": True},
             "player": {"id": 1, "lap": lap, "in_pit": in_pit}, "cars": [{"id": 1, "frac": 0.3}],
             "plans": [plan], "call": {"recommended": "A"}, "guide": None,
             "tyres": {"laps_left": None, "worst_wheel": None, "sets_used": 1, "failed": [],
                       "punctured": list(punctured)}}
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

    def test_said_once_at_once_with_the_box_call(self):
        calls = PitCalls()
        take = stop(7, new_tyres=True, corners=["RL", "RR"])
        state = make_state(lap=7, punctured=["RL"], take=take)
        said = calls.update(state)                                        # at once: no settling
        self.assertEqual(said, ["Puncture, rear left. Box this lap. Fuel, 40 litres. Rear Tyres. Keep Fronts."])
        self.assertTrue(said[0].urgent)
        self.assertEqual(self.run_calls(calls, lap=7, punctured=["RL"], take=take, t=101.0), [])   # once

    def test_a_lap_the_driver_stays_out_on_still_gets_its_box_call(self):
        # Said once, as lap 7's box call; the car stays out with the tyre still down: lap 8's box call
        # is said as any stop's is (not swallowed by the puncture call already said), the puncture not again.
        calls = PitCalls()
        said = self.run_calls(calls, lap=7, punctured=["RL"], take=stop(7, new_tyres=True, corners=["RL", "RR"]))
        self.assertEqual(said, ["Puncture, rear left. Box this lap. Fuel, 40 litres. Rear Tyres. Keep Fronts."])
        said = self.run_calls(calls, t=200.0, lap=8, punctured=["RL"],
                              take=stop(8, new_tyres=True, corners=["RL", "RR"]))
        self.assertEqual(said, ["Box this lap. Fuel, 40 litres. Rear Tyres. Keep Fronts."])

    def test_with_the_stop_not_this_lap_it_is_still_box_this_lap(self):
        said = PitCalls().update(make_state(lap=7, punctured=["FL", "FR"]))
        self.assertEqual(said, ["Puncture, front left and front right. Box this lap."])

    def test_no_call_in_the_pit_lane(self):
        self.assertEqual(self.run_calls(PitCalls(), lap=7, in_pit=True, punctured=["FL"]), [])

    def test_a_failed_tyre_that_is_the_puncture_is_one_call(self):
        calls, said = PitCalls(), []
        for i in range(10):                                     # long enough for a failed-tyre call to settle
            state = make_state(lap=7, punctured=["FL"])
            state["session"]["elapsed_s"] = 100.0 + i * 0.5
            state["tyres"]["failed"] = ["FL"]
            said += calls.update(state)
        self.assertEqual(said, ["Puncture, front left. Box this lap."])

    def test_no_tyre_warning_beside_it(self):
        calls, said = PitCalls(), []
        for i in range(10):
            state = make_state(lap=7, punctured=["FL"])
            state["session"]["elapsed_s"] = 100.0 + i * 0.5
            state["tyres"].update(laps_left=1.0, worst_wheel="RL", tread_pct=[60.0, 60.0, 27.0, 30.0],
                                  threshold_pct=25.0)
            said += calls.update(state)
        self.assertEqual(said, ["Puncture, front left. Box this lap."])

    def test_not_said_again_after_a_stop_that_left_the_tyre_down(self):
        # In and out with the tyre not changed (the same set, still punctured): the puncture is not
        # said again; the box call for the lap is.
        calls = PitCalls()
        take = stop(7, new_tyres=True, corners=["FL", "FR"])
        self.assertEqual(len(self.run_calls(calls, lap=7, punctured=["FL"], take=take)), 1)
        self.run_calls(calls, t=150.0, lap=7, in_pit=True, punctured=["FL"], take=take)
        said = self.run_calls(calls, t=200.0, lap=8, punctured=["FL"], take=stop(8, new_tyres=True, corners=["FL", "FR"]))
        self.assertFalse(any("Puncture" in s for s in said), said)


class Car:
    """A made-up LMGT3 on Mediums round a 5 km track for an Engineer, twenty updates a lap."""

    def __init__(self, eng, calls=None, race_s=3600.0, fuel=90.0):
        self.eng, self.calls, self.said = eng, calls, []
        self.race_s, self.fuel = race_s, fuel
        self.tread = [100.0] * 4
        self.laps, self.et, self.lap_start, self.last = 0, 0.0, 0.0, None
        self.in_pit = False
        self.flat = [False] * 4
        self.pressure = [175.0, 176.0, 168.0, 169.0]
        self.leak = None                     # (wheel, kPa lost each update)
        self.state = None

    def frame(self, frac):
        me = CarSnap(id=1, number="94", driver="You", cls="LMGT3", place=1, laps=self.laps, lap_frac=frac, x=0.0,
                     y=0.0, speed_kph=0.0 if self.in_pit else 200.0, in_pit=self.in_pit, last_lap_s=self.last,
                     best_lap_s=self.last, lap_start_s=self.lap_start)
        snap = Snapshot(elapsed_s=self.et, time_left_s=max(0.0, self.race_s - self.et), flag="green",
                        yellow_sectors=[False] * 3, cars=[me], player_id=1, fuel_l=self.fuel, fuel_capacity_l=100.0,
                        energy_pct=None, track_name="Test Ring", track_length_m=5000.0,
                        tyre_tread_pct=list(self.tread), tyre_compound="Medium",
                        extra={"game": "lmu", "compounds_available": ["Medium", "Wet"],
                               "tyre_flat": list(self.flat), "tyre_pressure_kpa": list(self.pressure)})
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
            if self.leak:
                self.pressure[self.leak[0]] -= self.leak[1]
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
        self.assertEqual(self.before["tyres"]["punctured"], [])
        self.assertGreater(self.before["next_stop"]["lap"] or 99, 5)       # no stop this lap before it

    def test_a_flat_tyre_is_called_shown_and_planned_for(self):
        car = self.car
        car.flat[0] = True
        state = car.part(0.3, start=0.2)
        self.assertEqual(state["tyres"]["punctured"], ["FL"])
        self.assertEqual(state["call"]["headline"], "Box this lap: puncture, front left.")
        ns = state["next_stop"]
        self.assertEqual((ns["phase"], ns["lap"], ns["laps_until"], ns["puncture"]), ("box", 5, 0, ["FL"]))
        self.assertIn("FL", ns["take"].get("corners") or ["FL", "FR", "RL", "RR"])
        self.assertTrue(ns["take"]["new_tyres"])
        self.assertEqual(ns["setup"]["tyres"], "Front Mediums. Keep Rears")
        said = [s for s in car.said if "Puncture" in s]
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("Puncture, front left. Box this lap. "), said[0])
        self.assertTrue(said[0].endswith("Front Mediums. Keep Rears."), said[0])
        self.assertNotIn("slick", said[0].lower())
        self.assertFalse(any(s.startswith("Box this lap.") for s in car.said))          # not twice
        # The tread is % left on the screens, as before: the puncture changes nothing of that.
        self.assertEqual(state["tyres"]["tread_pct"][0], round(car.tread[0] + 0.05, 1))

        # Into the pits: no call there; the new fronts go on, the flag goes off; out again and it is gone.
        car.part(0.95, start=0.3)
        car.in_pit = True
        n = len(car.said)
        car.part(1.0, start=0.95)
        car.laps, car.lap_start, car.et = car.laps + 1, car.lap_start + 100.0, car.lap_start + 100.0
        car.frame(0.0)
        car.flat[0] = False
        car.tread[0] = car.tread[1] = 100.0
        car.pressure = [140.0, 141.0, 170.0, 171.0]
        car.et += 20.0
        in_box = car.frame(0.02)
        self.assertEqual(in_box["tyres"]["punctured"], [])
        self.assertFalse(any("Puncture" in s for s in car.said[n:]))
        car.in_pit = False
        car.et += 10.0
        out = car.frame(0.05)
        self.assertEqual(out["tyres"]["punctured"], [])
        self.assertNotIn("puncture", out["call"]["headline"].lower())
        self.assertNotIn("puncture", out["next_stop"])

    def test_a_slow_loss_through_the_engineer(self):
        car = self.car
        car.leak = (3, 4.0)                                                  # 4 kPa an update off the rear right
        car.part(0.6, start=0.2)
        car.leak = None
        car.part(0.7, start=0.6)
        self.assertEqual(car.state["tyres"]["punctured"], ["RR"])
        self.assertEqual(car.state["tyres"]["puncture_by"], {"RR": "pressure"})
        self.assertEqual(car.state["next_stop"]["setup"]["tyres"], "Rear Mediums. Keep Fronts")
        self.assertEqual(len([s for s in car.said if s.startswith("Puncture, rear right. Box this lap.")]), 1)

    def into_the_pits(self):
        car = self.car
        car.part(0.95, start=0.5)
        car.in_pit = True
        car.part(1.0, start=0.95)
        car.laps, car.lap_start, car.et = car.laps + 1, car.lap_start + 100.0, car.lap_start + 100.0
        return car.frame(0.0)

    def test_in_the_pits_with_the_tyre_still_down_this_stop_fits_it(self):
        self.car.flat[0] = True
        self.car.part(0.5, start=0.2)
        pit = self.into_the_pits()
        self.assertEqual(pit["tyres"]["punctured"], ["FL"])                   # not changed yet
        self.assertEqual(pit["next_stop"]["phase"], "pit")
        self.assertEqual(pit["next_stop"]["setup"]["tyres"], "Front Mediums. Keep Rears")   # never "Keep These Tyres"
        self.assertEqual(pit["next_stop"]["countdown"]["tyres"], "Front Mediums. Keep Rears")

    def test_a_locked_plan_counts_down_to_the_puncture_stop(self):
        car = self.car
        plan = car.state["plans"][0]
        self.assertIsNotNone(car.eng.select_plan(plan["id"]))
        before = car.part(0.3, start=0.2)["guide"]
        self.assertGreater(before["stop_lap"], 5)
        car.flat[0] = True
        state = car.part(0.5, start=0.3)
        g, ns = state["guide"], state["next_stop"]
        self.assertEqual((g["phase"], g["headline"], g["stop_lap"], g["laps_until"]), ("box", "BOX THIS LAP", 5, 0))
        self.assertEqual(g["take"]["corners"], ["FL", "FR"])
        self.assertEqual((ns["source"], ns["lap"], ns["setup"]["tyres"]), ("locked", 5, "Front Mediums. Keep Rears"))
        pit = self.into_the_pits()
        self.assertEqual(pit["guide"]["phase"], "pit")
        self.assertEqual((pit["guide"]["take"]["corners"], pit["next_stop"]["setup"]["tyres"]),
                         (["FL", "FR"], "Front Mediums. Keep Rears"))
        self.assertEqual(pit["next_stop"]["countdown"]["tyres"], "Front Mediums. Keep Rears")

    def test_no_new_set_left_the_stop_fits_the_axle_all_the_same(self):
        car = Car(Engineer(log_dir=None, tyre_sets=1), calls=PitCalls())
        for _ in range(4):
            car.lap()
        car.part(0.2)
        car.flat[1] = True
        ns = car.part(0.4, start=0.2)["next_stop"]
        self.assertEqual((ns["phase"], ns["lap"], ns["take"]["corners"]), ("box", 5, ["FL", "FR"]))
        self.assertEqual(ns["setup"]["tyres"], "Front Mediums. Keep Rears")
        self.assertIsNotNone(ns["take"].get("add_l"))                       # the fill is kept
        self.assertEqual([s for s in car.said if "Puncture" in s],
                         [f"Puncture, front right. Box this lap. {ns['setup']['words']}"])

    def test_with_no_burn_figure_the_stop_is_the_tyres_alone(self):
        car = Car(Engineer(log_dir=None), calls=PitCalls())
        car.part(0.2)                                                        # lap 1: nothing measured yet
        car.flat[2] = True
        ns = car.part(0.4, start=0.2)["next_stop"]
        self.assertEqual((ns["phase"], ns["lap"], ns["laps_until"]), ("box", 1, 0))
        self.assertTrue(ns["take"]["fuel_unknown"])
        self.assertEqual(ns["take"]["corners"], ["RL", "RR"])
        self.assertEqual((ns["setup"]["fuel"], ns["setup"]["words"]), ("", "Rear Mediums. Keep Fronts."))
        self.assertEqual([s for s in car.said if "Puncture" in s],
                         ["Puncture, rear left. Box this lap. Rear Mediums. Keep Fronts."])
        self.assertFalse(any("No fuel" in s for s in car.said))

    def test_normal_running_gives_no_call(self):
        car = self.car
        for lap in range(3):
            car.pressure = [p + 1.0 for p in car.pressure]                   # still warming a little
            car.lap()
        self.assertEqual(car.state["tyres"]["punctured"], [])
        self.assertFalse(any("Puncture" in s for s in car.said))


class TyreStateTests(unittest.TestCase):
    def test_the_state_always_has_the_keys(self):
        t = TyreTracker()
        t.update(0, 0.1, [100.0] * 4, False)
        s = t.state()
        self.assertEqual((s["punctured"], s["puncture_by"], s["pressure_kpa"]), ([], {}, None))


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pit = (WEB / "pit.html").read_text(encoding="utf-8")
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")
        cls.tabs = (WEB / "tabs.js").read_text(encoding="utf-8")

    def test_the_pit_screen_calls_it_before_a_failed_tyre_and_not_in_the_pits(self):
        call = self.pit[self.pit.index("function drawCall"):]
        self.assertIn("!p.in_pit && s.tyres ? s.tyres.punctured || []", call)
        self.assertLess(call.index("else if (punct.length)"), call.index("else if (failed.length)"))
        self.assertIn("head = 'BOX THIS LAP'; sub = punctText(punct)", call)
        self.assertIn("const punctText = list => 'Puncture, '", self.pit)
        self.assertIn("punctText(t.punctured) + ': box this lap'", self.pit)

    def test_main_and_the_tabs_show_it(self):
        self.assertIn("(t.punctured || []).includes(w)", self.main)
        self.assertIn("Puncture: ${t.punctured.join(' and ')}", self.main)
        self.assertLess(self.tabs.index("s.tyres.punctured"), self.tabs.index("s.tyres.failed"))
        # Main's countdown with a puncture's stop that has no burn figure: the tyres alone, no "about undefined s".
        self.assertIn("t.fuel_ratio != null || t.fuel_unknown ? []", self.main)
        self.assertIn("if (t.est_stop_s != null) bits.push('about '", self.main)


if __name__ == "__main__":
    unittest.main()
