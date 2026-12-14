"""The pit-stop log (race_engineer/pitlog.py): live stops, and stops read back from a saved session."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import history  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.pitlog import PitStopTracker, reasons, session_stops  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402


def snap(t, fuel, energy=None, tread=(60, 60, 60, 60), compound="Medium", **extra):
    return SimpleNamespace(elapsed_s=t, fuel_l=fuel, energy_pct=energy, tyre_tread_pct=list(tread),
                           tyre_compound=compound, extra=extra)


def car(in_pit, kph=150.0):
    return SimpleNamespace(in_pit=in_pit, speed_kph=kph)


class LiveTests(unittest.TestCase):
    def drive(self, tr, t0, pit_s=40, still_s=25, **kw):
        """Down the pit lane: in at t0, stood still in the middle, out at t0 + pit_s."""
        t = t0
        tr.update(snap(t - 1, 10.0, 20.0), car(False), 13, kw.get("expect"))
        while t <= t0 + pit_s:
            still = t0 + (pit_s - still_s) / 2 <= t < t0 + (pit_s + still_s) / 2
            fuel = 10.0 if t < t0 + pit_s / 2 else 60.0
            tread = (60, 60, 60, 60) if t < t0 + pit_s / 2 else kw.get("after", (100, 100, 60, 60))
            extra = kw.get("extra", lambda t: {})(t)
            tr.update(snap(t, fuel, 20.0 if fuel < 60 else 95.0, tread, **extra), car(True, 0 if still else 60),
                      13, kw.get("expect"), kw.get("served", lambda t: 0)(t))
            t += 0.5
        tr.update(snap(t, 60.0, 95.0, kw.get("after", (100, 100, 60, 60))), car(False), 13, kw.get("expect"),
                  kw.get("served", lambda t: 0)(t))
        return tr.stops[-1]

    def test_a_stop(self):
        tr = PitStopTracker()
        st = self.drive(tr, 1000, expect={"est_stop_s": 50, "plan": "Run long"})
        self.assertEqual(st["lap"], 13)
        self.assertAlmostEqual(st["lane_s"], 41.0, delta=1)
        self.assertAlmostEqual(st["still_s"], 25.0, delta=1)
        self.assertEqual((st["fuel_added_l"], st["energy_added_pct"], st["tyres"]), (50.0, 75.0, ["FL", "FR"]))
        self.assertEqual((st["expected_s"], st["plan"], st["why"]), (50, "Run long", []))
        self.assertEqual([s["n"] for s in tr.take_for_log()], [1])
        self.assertEqual(tr.take_for_log(), [])
        self.assertEqual(tr.state()["stops"][0]["n"], 1)

    def test_contact_and_repair_in_the_pit_lane(self):
        tr = PitStopTracker()
        st = self.drive(tr, 1000, extra=lambda t: {"impact_s": 990.0 if t < 1010 else 1010.0, "impact_force": 3000.0,
                                                   "damage": 4 if t < 1030 else 0})
        self.assertEqual(st["contact"], {"at_s": 1010.0, "force": 3000.0})
        self.assertTrue(st["repaired"])
        self.assertEqual(st["why"], ["contact in the pit lane", "damage repaired"])

    def test_an_old_impact_is_not_pit_lane_contact(self):
        tr = PitStopTracker()
        st = self.drive(tr, 1000, extra=lambda t: {"impact_s": 500.0, "damage": 0})
        self.assertIsNone(st["contact"])

    def test_penalty_served_and_slow_against_the_pit_menu(self):
        tr = PitStopTracker()
        st = self.drive(tr, 1000, still_s=30, served=lambda t: 1 if t > 1020 else 0,
                        extra=lambda t: {"pit_menu_stop_s": 20.0})
        self.assertTrue(st["penalty_served"])
        self.assertIn("stood 10 s longer than the pit menu's estimate", st["why"])

    def test_leaving_the_garage_is_not_a_stop(self):
        tr = PitStopTracker()
        for t in range(10):
            tr.update(snap(t, 60.0), car(True, 0), 1)
        tr.update(snap(11, 60.0), car(False), 1)
        self.assertEqual(tr.stops, [])

    def test_reasons(self):
        self.assertEqual(reasons({"driver_change": True}), ["driver change"])
        self.assertEqual(reasons({"expected_s": 60}, loss_s=75), ["lost 15 s more than planned"])
        self.assertEqual(reasons({"expected_s": 60}, loss_s=65), [])


def lap(n, t, pitted=False, fuel=50.0, energy=None, tread=None, s1=40.0, clean=True, **kw):
    return dict(lap=n, lap_time_s=t, pitted=pitted, clean=clean and not pitted, fuel_l=fuel, fuel_used_l=3.0,
                energy_pct=energy, energy_used=4.0 if energy is not None else None,
                tread_pct=tread, sectors_s=[s1, 40.0, t - s1 - 40.0], **kw)


class SavedTests(unittest.TestCase):
    def race(self):
        laps, fuel, energy, tread = [], 90.0, 95.0, 100.0
        for n in range(1, 41):
            pitted, t, s1 = False, 120.0, 40.0
            if n in (12, 13, 24, 25):
                pitted = True
                t = 125.0 if n in (12, 24) else 160.0
                s1 = 72.0 if n == 13 else 85.0 if n == 25 else 40.0
                if n == 25:
                    t = 173.0                   # the second stop: 13 s longer in the box
            if n in (13, 25):
                fuel, energy, tread = 90.0, 95.0, 100.0 if n == 13 else tread
            else:
                fuel, energy, tread = fuel - 3, energy - 4, tread - 1.5
            laps.append(lap(n, t, pitted, fuel, energy, [tread] * 4, s1))
        laps[0]["pitted"] = True                 # the start (from the pit lane): not a stop
        return laps

    def test_stops_from_an_old_log(self):
        stops = session_stops(self.race())
        self.assertEqual([s["laps"] for s in stops], [[12, 13], [24, 25]])
        a, b = stops
        self.assertTrue(a["inferred"])
        self.assertEqual((a["loss_s"], b["loss_s"]), (45.0, 58.0))
        self.assertEqual(a["tyres"], ["FL", "FR", "RL", "RR"])
        self.assertEqual(b["tyres"], [])
        self.assertEqual(a["fuel_added_l"], 39.0)      # 57 L at the line before, 2 laps of 3 L, 90 L after
        self.assertEqual(a["why"], [])
        self.assertIn("lost 13 s more than stop 1, which did as much or more", b["why"])
        self.assertTrue(any("first sector (the pit box)" in w for w in b["why"]))

    def test_a_drive_through_in_an_old_log(self):
        laps = [lap(n, 120.0, fuel=90.0 - 3 * n) for n in range(1, 11)]
        laps[4] = lap(5, 145.0, True, 90.0 - 15)
        stops = session_stops(laps)
        self.assertEqual(stops[0]["loss_s"], 25.0)
        self.assertIn("no fuel, energy or tyres went in: a drive-through?", stops[0]["why"])

    def test_recorded_stops_are_used(self):
        laps = self.race()
        laps[13]["stops"] = [{"n": 1, "lap": 12, "lane_s": 55.0, "still_s": 30.0, "fuel_added_l": 70.0,
                              "tyres": ["FL"], "contact": {"at_s": 1.0, "force": 9.0}, "repaired": False,
                              "expected_s": 50, "plan": "Run long"}]
        a = session_stops(laps)[0]
        self.assertFalse(a["inferred"])
        self.assertEqual((a["lane_s"], a["tyres"], a["plan"]), (55.0, ["FL"], "Run long"))
        self.assertEqual(a["why"], ["contact in the pit lane"])

    def test_history_session_has_stops(self):
        d = Path(tempfile.mkdtemp())
        (d / "test-track").mkdir()
        f = d / "test-track" / "20261214-120000.jsonl"
        f.write_text("\n".join(json.dumps(r) for r in [{"type": "session", "track": "Test"}] + self.race()),
                     encoding="utf-8")
        self.assertEqual(len(history.session(d, "test-track", f.name)["stops"]), 2)


class EngineerTests(unittest.TestCase):
    def test_demo_stop_logged(self):
        d = tempfile.mkdtemp()
        sim = Simulator(race_minutes=60, speed=1000)
        eng = Engineer(strategist=Strategist(enabled=False), log_dir=d)
        st = None
        for _ in range(400000):
            st = eng.update(sim.poll())
            if st["pit_log"]["stops"] and not st["pit_log"]["in_progress"] and \
                    any(r.get("stops") for r in eng.lap_log):
                break
        stop = st["pit_log"]["stops"][0]
        self.assertGreater(stop["lane_s"], 10)
        self.assertGreater(stop["fuel_added_l"], 10)
        self.assertIsNotNone(stop["expected_s"])
        f = next(Path(d).rglob("*.jsonl"))
        saved = history.session(d, f.parent.name, f.name)["stops"]
        self.assertFalse(saved[0]["inferred"])
        self.assertEqual(saved[0]["lane_s"], stop["lane_s"])


if __name__ == "__main__":
    unittest.main()
