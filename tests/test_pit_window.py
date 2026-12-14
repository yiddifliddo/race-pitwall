"""The pit window (plans.py pit_window): from the earliest lap a stop keeps the fewest stops to the
latest the car allows, and how it is said (pitcalls.py) and carried in the state (engineer.py)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.pitcalls import PitCalls, plans_words, window_words  # noqa: E402
from race_engineer.plans import build_plans  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402

RACE = dict(current_lap=1, lap_frac=0.0, laps_to_finish=40, fuel_l=50, fuel_per_lap=5.0, capacity_l=50.0)


class WindowTests(unittest.TestCase):
    def test_window_on_the_run_long_plan(self):
        plans = build_plans(**RACE)
        long_ = next(p for p in plans if p["key"] == "long")
        w = long_["window"]
        self.assertEqual(w, {"from": 4, "to": long_["stops"][0]["lap"], "stops": long_["stop_count"]})
        self.assertTrue(all("window" not in p for p in plans if p["key"] != "long"))

    def test_earlier_than_the_window_needs_another_stop(self):
        w = build_plans(**RACE)[0]["window"]
        # From lap w["from"] - 1 the rest no longer fits in the same stops: the "Pit now" plan run then
        # (one lap before the window) has one stop more.
        before = build_plans(**dict(RACE, current_lap=w["from"] - 1,
                                    fuel_l=50 - 5.0 * (w["from"] - 2), laps_to_finish=40 - (w["from"] - 2)))
        now = next(p for p in before if p["key"] == "now")
        self.assertEqual(now["stops"][0]["lap"], w["from"] - 1)
        self.assertEqual(now["stop_count"], w["stops"] + 1)
        inside = build_plans(**dict(RACE, current_lap=w["from"],
                                    fuel_l=50 - 5.0 * (w["from"] - 1), laps_to_finish=40 - (w["from"] - 1)))
        now = next(p for p in inside if p["key"] == "now")
        self.assertEqual(now["stop_count"], w["stops"])

    def test_energy_limits_too(self):
        w = build_plans(**dict(RACE, laps_to_finish=25, energy_pct=100.0, energy_per_lap=8.0))[0]["window"]
        self.assertEqual(w, {"from": 7, "to": 9, "stops": 2})

    def test_no_stop_no_window(self):
        self.assertIsNone(build_plans(**dict(RACE, laps_to_finish=8))[0]["window"])

    def test_in_the_state_through_a_demo_race(self):
        sim = Simulator(race_minutes=40, speed=1000)
        eng = Engineer(strategist=Strategist(enabled=False), log_dir=tempfile.mkdtemp())
        seen = []
        for _ in range(200000):
            st = eng.update(sim.poll())
            if st["session"].get("finished"):
                break
            if st.get("pit_window"):
                seen.append((st["player"]["lap"], st["pit_window"]))
        self.assertTrue(seen)
        for lap, w in seen:
            self.assertLessEqual(w["from"], w["to"])
            self.assertGreaterEqual(w["from"], lap)


class WordsTests(unittest.TestCase):
    def test_words(self):
        self.assertEqual(window_words({"from": 25, "to": 33}, 20), "Pit window lap 25 to 33.")
        self.assertEqual(window_words({"from": 25, "to": 33}, 27), "Pit window open, box by lap 33.")
        self.assertEqual(window_words({"from": 25, "to": 33}, 34), "")
        self.assertEqual(window_words(None, 3), "")
        w = plans_words([{"id": "A", "name": "Run long", "stops": [{"lap": 33}]}], None, 20,
                        window={"from": 25, "to": 33})
        self.assertEqual(w, "Plans ready. Plan A, run long: 1 stop, box lap 33. Pit window lap 25 to 33. "
                            "Which plan? Lock one on the pit screen.")

    def state(self, lap, t, guide=None, stops=0, plans=None, stop_lap=None):
        return {"session": {"elapsed_s": t, "race": True, "finished": False},
                "next_stop": {"lap": stop_lap, "phase": "run", "laps_until": None if stop_lap is None else 99},
                "player": {"id": 1, "lap": lap, "laps_done": lap - 1, "in_pit": False},
                "cars": [{"id": 1, "frac": 0.5, "pit_stops": stops}], "plans": plans or [],
                "call": {}, "guide": guide, "pit_window": {"from": 25, "to": 33, "stops": 2}}

    def run_laps(self, calls, laps, **kw):
        heard, t = [], 1000.0
        for lap in laps:
            for _ in range(2):
                t += 5
                heard += [(lap, c) for c in calls.update(self.state(lap, t, **kw))]
        return heard

    def test_said_once_when_it_opens(self):
        heard = self.run_laps(PitCalls(plan_calls=True), range(20, 34))
        self.assertEqual(heard, [(25, "Pit window open. Box between lap 25 and 33.")])
        self.assertFalse(heard[0][1].urgent)

    def test_not_when_the_stop_followed_is_outside_it(self):
        self.assertEqual(self.run_laps(PitCalls(plan_calls=True), range(20, 34), stop_lap=36), [])
        self.assertEqual(len(self.run_laps(PitCalls(plan_calls=True), range(20, 34), stop_lap=33)), 1)

    def test_not_twice_with_the_plans(self):
        plans = [{"id": "A", "key": "long", "name": "Run long", "stops": [{"lap": 35}]}]
        heard = self.run_laps(PitCalls(plan_calls=True), range(25, 30), plans=plans)
        self.assertEqual(len(heard), 1, heard)
        self.assertIn("Pit window open, box by lap 33.", heard[0][1])

    def test_off_without_plan_calls(self):
        self.assertEqual(self.run_laps(PitCalls(), range(20, 34)), [])


if __name__ == "__main__":
    unittest.main()
