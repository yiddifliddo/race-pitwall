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
from race_engineer.rejoin import ENTRY_WATCH_S  # noqa: E402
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
        tr.update(snap(t - 5, 10.0, 20.0), car(False), 13, kw.get("expect"))    # watched on the track before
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

    def test_a_small_bump_in_the_pit_lane_is_contact_as_the_hit_tracker_has_it(self):
        # One rule for the same reading: any new impact the game records, whatever its size, is
        # something hit (hits.py, which has no floor on the size: only the game's LAST impact can be
        # read, so a small one may be all that is left of a big one). With a floor in hits.py only,
        # a bump of size 5 was "contact" here and "nothing hit" there.
        from race_engineer.hits import HitTracker
        tr = PitStopTracker()
        st = self.drive(tr, 1000, extra=lambda t: {"impact_s": 500.0 if t < 1030 else 1030.0, "impact_force": 5.0,
                                                   "damage": 0})
        self.assertEqual(st["contact"], {"at_s": 1030.0, "force": 5.0})
        self.assertIn("contact in the pit lane", st["why"])
        h = HitTracker()
        h._note_impact({"impact_s": 1030.0, "impact_force": 5.0})
        self.assertEqual((h._impact_given, h._impact_at), (True, 1030.0))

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

    def test_first_seen_standing_in_the_box_is_kept_and_marked(self):
        # A saved race resumed with the car in its box: the game says "not in the pits" for one update
        # (the car at 0 mph), then "in the pits". It did not drive in then: the stop is kept, with what
        # it took on, and marked, so nothing is learnt from its lane or the time it stood.
        tr = PitStopTracker()
        tr.update(snap(999.5, 10.0, 20.0), car(False, 0), 21)
        t = 1000.0
        while t <= 1058.0:
            fuel, kph = (10.0 if t < 1020.0 else 60.0), (0 if t < 1048.0 else 60)
            tr.update(snap(t, fuel, 20.0 if fuel < 60 else 95.0), car(True, kph), 21)
            t += 0.5
        tr.update(snap(t, 60.0, 95.0), car(False), 21)
        st = tr.stops[-1]
        self.assertFalse(st["entry_seen"])
        self.assertEqual((st["in_s"], st["box_at_s"], st["fuel_added_l"]), (1000.0, 1000.5, 50.0))
        self.assertAlmostEqual(st["still_s"], 47.5, delta=0.6)             # from when it was first seen only
        # Driven in at pit speed, or even at 4 mph (6.5 km/h): its entry was seen. Under 3 mph (5 km/h,
        # the line the rejoin sums use for standing): it was standing there already.
        self.assertTrue(self.drive(PitStopTracker(), 1000)["entry_seen"])
        for kph, seen in ((6.5, True), (4.5, False)):
            tr = PitStopTracker()
            tr.update(snap(990.0, 10.0), car(False), 21)
            tr.update(snap(999.5, 10.0), car(False), 21)
            tr.update(snap(1000.0, 10.0), car(True, kph), 21)
            tr.update(snap(1010.0, 10.0), car(False), 21)
            self.assertEqual(tr.stops[-1]["entry_seen"], seen, kph)

    def test_first_seen_rolling_down_the_pit_lane_is_marked_too(self):
        # The same start with the car part-way down the lane at 37 mph (60 km/h): "not in the pits" for
        # the one update, then "in the pits". It was watched on the track for a moment only, so where
        # it went in is not known: marked, and nothing learnt from it. Watched for two seconds or
        # more first (the rejoin sums' own line, rejoin.entry_seen): its entry was seen.
        for before, seen in (((999.9,), False), ((998.5, 999.9), False), ((997.9, 999.9), True), ((900.0, 999.9), True)):
            tr = PitStopTracker()
            for t in before:
                tr.update(snap(t, 10.0), car(False, 60.0), 21)
            tr.update(snap(1000.0, 10.0), car(True, 60.0), 21)
            for t in range(1008, 1030):
                tr.update(snap(float(t), 10.0), car(True, 0.0), 21)
            tr.update(snap(1040.0, 10.0), car(False), 21)
            st = tr.stops[-1]
            self.assertEqual((st["entry_seen"], st["in_s"], st["box_at_s"]), (seen, 1000.0, 1008.0), before)
        self.assertEqual(ENTRY_WATCH_S, 2.0)

    def test_reasons(self):
        self.assertEqual(reasons({"driver_change": True}), ["driver change"])
        self.assertEqual(reasons({"expected_s": 60}, loss_s=75), ["lost 15 s more than planned"])
        self.assertEqual(reasons({"expected_s": 60}, loss_s=65), [])

    def test_the_repair_the_estimate_left_out(self):
        # The Barcelona race of 16 December 2026 (its figures copied in): the estimate at the pit
        # entry 18.2 s, no repair in it; 3 dents repaired (the menu's "Repair Body (30s)"); stood 51.0 s.
        # The menu's setting at the pit entry was not recorded then: neither the game nor the driver is blamed.
        stop = {"repaired": True, "still_s": 51.0, "menu_still_s": 18.2457, "menu_base_s": 18.2,
                "menu_repair_in_s": 0.0, "repair_s": 30.0}
        self.assertEqual(reasons(stop), ["damage repaired", "the pit menu's estimate (18 s) held no repair (30 s)"])
        # The menu read as set to repair at the pit entry: the estimate left the repair out.
        self.assertEqual(reasons(dict(stop, menu_repair_set=True)),
                         ["damage repaired", "the pit menu's estimate (18 s) left out the repair (30 s)"])
        # "Do Not Repair" at the pit entry, the repair chosen in the box: the estimate was right for
        # the menu as set. Still held against the estimate with the repair: 51.0 against 48.2 is not slow.
        self.assertEqual(reasons(dict(stop, menu_repair_set=False)), ["damage repaired", "repair chosen in the box (30 s)"])
        self.assertEqual(reasons(dict(stop, menu_repair_set=False, still_s=57.2))[-1],
                         "stood 9 s longer than the pit menu's estimate with the repair")
        # Held against the estimate with the repair (48.2 s): 9 s longer than that is still said.
        self.assertEqual(reasons(dict(stop, still_s=57.2))[-1], "stood 9 s longer than the pit menu's estimate with the repair")
        # A total that held the repair (48.2 = 18.2 + 30): nothing left out, nothing slow.
        self.assertEqual(reasons(dict(stop, menu_still_s=48.2, menu_repair_in_s=30.0)), ["damage repaired"])
        # The record as that race's log has it (no menu_repair_in_s, no repair_s): against the estimate alone.
        old = {"repaired": True, "still_s": 51.0, "menu_still_s": 18.24565887451172}
        self.assertEqual(reasons(old), ["damage repaired", "stood 33 s longer than the pit menu's estimate"])

    def test_the_repair_left_out_live(self):
        # The stop as the tracker sees it: the game's estimate without the repair, the app's 30 s.
        from race_engineer import stoptime
        tr = PitStopTracker()
        extra = {"game": "lmu", "repair_set": True, "pit_menu_stop_s": 18.2457, "pit_menu_repair_s": 30.0,
                 "pit_menu_estimate": {"total": 18.2457, "fuel": 18.2457, "tires": 0.0}}
        live = {"game_stop": stoptime.game_stop(extra), "repair_s": 30.0, "repair_from": "game", "game_repair_s": 30.0}
        t = 1716.6
        tr.update(snap(t - 1, 48.5, 54.4, damage=3, **extra), car(False), 15, {"est_stop_s": 78}, live=live)
        while t <= 1716.6 + 76.8:
            still = 1730.0 <= t < 1781.0                                 # 51 s stood in the box
            fixed = t >= 1760.0
            tr.update(snap(t, 84.9 if fixed else 48.5, 100.0 if fixed else 54.4, damage=0 if fixed else 3, **extra),
                      car(True, 0 if still else 60), 15, {"est_stop_s": 78}, live=live)
            t += 0.5
        tr.update(snap(t, 84.9, 100.0, damage=0, **extra), car(False), 15, {"est_stop_s": 78}, live=live)
        st = tr.stops[-1]
        self.assertEqual((st["menu_repair_in_s"], st["menu_base_s"], st["repair_s"]), (0.0, 18.2, 30.0))
        self.assertIs(st["menu_repair_set"], True)                       # as read at the pit entry
        self.assertAlmostEqual(st["still_s"], 51.0, delta=1)
        self.assertEqual(st["why"], ["damage repaired", "the pit menu's estimate (18 s) left out the repair (30 s)"])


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
        # A stop first seen part-way through keeps its mark, so the review page can say its times
        # are not the whole stop's. A record from before the mark was kept has none (not "false").
        self.assertIsNone(a["entry_seen"])
        laps[13]["stops"][0]["entry_seen"] = False
        self.assertIs(session_stops(laps)[0]["entry_seen"], False)
        laps[13]["stops"][0]["entry_seen"] = True
        self.assertIs(session_stops(laps)[0]["entry_seen"], True)

    def test_the_barcelona_stop_from_its_log(self):
        # Laps 12 to 18 and the stop record of the Barcelona race of 16 December 2026, as its lap log
        # has them (figures copied in; no real log is read): lap 15 the in-lap, 16 the out-lap.
        rows = [lap(12, 105.825, fuel=56.03, energy=63.13), lap(13, 106.169, fuel=53.44, energy=60.09),
                lap(14, 106.422, fuel=50.92, energy=57.14),
                dict(lap(15, 113.4, True, 48.53, 54.39), lap_time_s=None, sectors_s=None),
                dict(lap(16, 181.136, True, 82.38, 97.03), sectors_s=[104.762, 42.888, 33.486]),
                lap(17, 107.663, fuel=79.86, energy=94.1), lap(18, 107.673, fuel=77.21, energy=90.97)]
        rows[4]["stops"] = [{"n": 1, "lap": 15, "in_s": 1716.6, "out_s": 1793.4, "lane_s": 76.8, "still_s": 51.0,
                             "fuel_added_l": 36.4, "energy_added_pct": 45.6, "tyres": [], "driver_change": False,
                             "penalty_served": False, "contact": None, "repaired": True, "expected_s": 50,
                             "plan": "Pit now", "menu_still_s": 18.24565887451172}]
        s = session_stops(rows)[0]
        self.assertEqual((s["laps"], s["lane_s"], s["still_s"], s["fuel_added_l"], s["energy_added_pct"]),
                         ([15, 16], 76.8, 51.0, 36.4, 45.6))
        self.assertFalse(s["inferred"])
        self.assertEqual(s["why"], ["damage repaired", "stood 33 s longer than the pit menu's estimate"])
        # The same stop recorded now: the repair the estimate did not hold is said, and is not "slow".
        rows[4]["stops"][0].update(menu_base_s=18.2, menu_repair_in_s=0.0, repair_s=30.0)
        self.assertEqual(session_stops(rows)[0]["why"],
                         ["damage repaired", "the pit menu's estimate (18 s) held no repair (30 s)"])
        rows[4]["stops"][0].update(menu_repair_set=True)                 # the menu read as set to repair
        self.assertEqual(session_stops(rows)[0]["why"],
                         ["damage repaired", "the pit menu's estimate (18 s) left out the repair (30 s)"])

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
        f = next(p for p in Path(d).rglob("*.jsonl") if not p.name.endswith(("-stops.jsonl", "-radio.jsonl")))  # the lap log
        saved = history.session(d, f.parent.name, f.name)["stops"]
        self.assertFalse(saved[0]["inferred"])
        self.assertEqual(saved[0]["lane_s"], stop["lane_s"])


if __name__ == "__main__":
    unittest.main()
