"""Traffic calls (race_engineer/traffic.py): a faster class closing from behind, and the blue flag."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from race_engineer import iracing_source  # noqa: E402
from race_engineer.model import CarSnap, Snapshot  # noqa: E402
from race_engineer.traffic import (Traffic, approach_words, class_word, faster_classes, save_traffic,  # noqa: E402
                                   saved_traffic)
from race_engineer.voice import TRAFFIC, URGENT, Announcer, Line  # noqa: E402

LENGTH = 5000.0                 # metres; GT3 laps 120 s, Hypercar laps 100 s


def car(i, cls, frac, best, in_pit=False, number=None):
    return CarSnap(id=i, number=number or str(i), driver="", cls=cls, place=i, laps=5, lap_frac=frac % 1.0,
                   x=0.0, y=0.0, speed_kph=200.0, in_pit=in_pit, last_lap_s=best, best_lap_s=best)


def snap(t, cars, **extra):
    return Snapshot(elapsed_s=t, time_left_s=3600, flag="green", yellow_sectors=[False] * 3, cars=cars,
                    player_id=1, fuel_l=50, fuel_capacity_l=100, energy_pct=None, track_name="Test",
                    track_length_m=LENGTH, extra=extra)


def chase(tr, start_gap_s, until_gap_s, others=(), dt=0.1, t0=100.0, **extra):
    """A Hypercar starting `start_gap_s` behind the GT3 player and gaining 0.2 s a second; returns
    [(time, gap, words), ...] of everything said."""
    said, t = [], t0
    me_frac, hy_frac = 0.5, 0.5 - start_gap_s / 100.0
    while True:
        gap = (me_frac - hy_frac) * 100.0
        if gap < until_gap_s:
            break
        cars = [car(1, "GT3", me_frac, 120.0), car(2, "Hypercar", hy_frac, 100.0, number="7")]
        cars += [c(me_frac, hy_frac) for c in others]
        tr.update(snap(t, cars, **extra))
        said += [(round(t, 1), round(gap, 2), str(c)) for c in tr.calls]
        me_frac += dt / 120.0
        hy_frac += dt / 120.0 + 0.2 * dt / 100.0          # gains 0.2 s of gap a second
        t += dt
    return said


class WordsTests(unittest.TestCase):
    def test_words(self):
        self.assertEqual(class_word("Hypercar", 2), "Two Hypercars")
        self.assertEqual(class_word("LMP2", 3), "Three LMP2 cars")
        self.assertEqual(class_word("LMGT3"), "GT3")
        self.assertEqual(approach_words(["Hypercar"], 5.0), "Hypercar behind, 5 seconds.")
        self.assertEqual(approach_words(["Hypercar", "Hypercar"], 3.0), "Two Hypercars, 3 seconds.")
        self.assertEqual(approach_words(["Hypercar", "LMP2"], 1.0), "Hypercar and LMP2, 1 second.")


class FasterTests(unittest.TestCase):
    def test_from_laps_names_and_the_game(self):
        cars = [car(1, "GT3", 0.5, 120.0), car(2, "Hypercar", 0.1, 100.0), car(3, "GT4", 0.2, 130.0)]
        self.assertEqual(faster_classes(cars, "GT3", {}), ({"Hypercar"}, "laps"))
        cars = [car(1, "GT3", 0.5, None), car(2, "LMP2", 0.1, None)]
        self.assertEqual(faster_classes(cars, "GT3", {}), ({"LMP2"}, "names"))
        self.assertEqual(faster_classes(cars, "GT3", {"class_rel_speed": {"GT3": 80, "LMP2": 90}})[0], {"LMP2"})
        self.assertEqual(faster_classes(cars, "GT3", {"class_est_lap_s": {"GT3": 120.0, "LMP2": 125.0}})[0], set())
        self.assertEqual(faster_classes([car(1, "GT3", 0.5, 120.0)], "GT3", {}), (set(), None))


class CallTests(unittest.TestCase):
    def test_five_three_one(self):
        said = chase(Traffic(), 7.0, 0.3)
        self.assertEqual([w for _t, _g, w in said],
                         ["Hypercar behind, 5 seconds.", "Hypercar, 3 seconds.", "Hypercar, 1 second."])
        for (_t, gap, _w), step in zip(said, (5.0, 3.0, 1.0)):
            self.assertTrue(step - 0.3 < gap <= step + 0.2, (gap, step))      # a little early, never late

    def test_first_seen_close_gets_the_step_it_is_at(self):
        said = chase(Traffic(), 2.6, 0.3)
        self.assertEqual([w for _t, _g, w in said], ["Hypercar, 3 seconds.", "Hypercar, 1 second."])

    def test_two_together(self):
        second = lambda me, hy: car(3, "Hypercar", hy - 0.008, 100.0)      # 0.8 s further back
        said = chase(Traffic(), 6.0, 2.5, others=[second])
        self.assertIn("Two Hypercars, 3 seconds.", [w for _t, _g, w in said])

    def test_not_closing_says_nothing(self):
        tr = Traffic()
        for i in range(100):
            tr.update(snap(100 + i * 0.1, [car(1, "GT3", 0.5 + i * 0.001, 120.0), car(2, "Hypercar", 0.48 + i * 0.001, 100.0)]))
            self.assertEqual(tr.calls, [])
        self.assertEqual(tr.update(snap(111, [car(1, "GT3", 0.6, 120.0), car(2, "Hypercar", 0.58, 100.0)]))["cars"][0]["cls"],
                         "Hypercar")

    def test_slower_class_and_off_and_quiet(self):
        tr = Traffic(calls_on=False)
        self.assertEqual(chase(tr, 7.0, 0.3), [])
        self.assertIsNotNone(tr._last_call)                              # steps go on quietly
        self.assertEqual(chase(Traffic(), 7.0, 0.3, full_course_yellow=True), [])
        self.assertEqual(chase(Traffic(), 7.0, 0.3, no_racing=True), [])

    def test_blue_flag_once(self):
        tr = Traffic()
        cars = [car(1, "GT3", 0.5, 120.0)]
        heard = []
        for i, blue in enumerate([False, True, True, True, False, True]):
            tr.update(snap(100 + i, cars, blue_flag=blue))
            heard += [str(c) for c in tr.calls]
        self.assertEqual(heard, ["Blue flag."])                         # gone for 1 s only: the same one
        for i in range(10):
            tr.update(snap(200 + i, cars, blue_flag=False))
        tr.update(snap(300, cars, blue_flag=True))
        self.assertEqual([str(c) for c in tr.calls], ["Blue flag."])
        st = tr.update(snap(301, cars, blue_flag=True))
        self.assertEqual((st["blue_flag"], st["blue_count"]), (True, 2))

    def test_state(self):
        tr = Traffic()
        chase(tr, 7.0, 3.5)
        st = tr._state(None, set(), None, [], False, None)
        self.assertEqual(st["cars"], [])
        st = tr.update(snap(1000, [car(1, "GT3", 0.5, 120.0), car(2, "Hypercar", 0.47, 100.0, number="7")]))
        self.assertEqual((st["active"], st["faster_classes"], st["cars"][0]["number"]), (True, ["Hypercar"], "7"))
        self.assertIn("Hypercar, 1 second.", tr.phrases())


class VoiceOrderTests(unittest.TestCase):
    def test_traffic_goes_ahead_of_info_behind_urgent_and_a_newer_one_replaces_it(self):
        clock = [0.0]

        class P:
            def start(self, h): pass
            def stop(self): pass
            def busy(self): return True
            def prepare(self, line): return line

        a = Announcer(P(), clock=lambda: clock[0])
        a.current = Line("a gap line", False, 0.0, 1)
        a.add(Line("info 2", False, 0.0, 2))
        a.add(Line("box", True, 0.0, 3))
        a.add(Line("Hypercar, 3 seconds.", False, 0.0, 4, priority=TRAFFIC, stale_s=1.5, tag="traffic"))
        a.add(Line("Hypercar, 1 second.", False, 0.0, 5, priority=TRAFFIC, stale_s=0.8, tag="traffic"))
        self.assertEqual([(l.text, l.rank) for l in a.queue], [("box", URGENT), ("Hypercar, 1 second.", TRAFFIC)])


class SettingsAndGameTests(unittest.TestCase):
    def test_saved_choice(self):
        d = Path(tempfile.mkdtemp())
        p = d / "settings.json"
        self.assertIsNone(saved_traffic(p))
        p.write_text(json.dumps({"launcher": {"speak": True}}), encoding="utf-8")
        save_traffic(p, False)
        data = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual((data["traffic_calls"], data["launcher"]["traffic_calls"]), (False, False))
        self.assertIs(saved_traffic(p), False)

    def test_iracing_class_speeds(self):
        drivers = [{"CarClassShortName": "GTP", "CarClassRelSpeed": 100, "CarClassEstLapTime": 95.0},
                   {"CarClassShortName": "GT3", "CarClassRelSpeed": 80, "CarClassEstLapTime": 110.0},
                   {"CarClassShortName": "", "CarIsPaceCar": 1, "CarClassRelSpeed": 1}]
        got = iracing_source.class_speeds(drivers)
        self.assertEqual(len(got["class_rel_speed"]), 2)
        self.assertEqual(sorted(got["class_est_lap_s"].values()), [95.0, 110.0])


class ServerTests(unittest.TestCase):
    def test_switch_through_the_voice_api(self):
        from race_engineer.server import App
        from race_engineer.simulator import Simulator
        from race_engineer.strategist import Strategist
        d = Path(tempfile.mkdtemp())
        app = App(lambda: Simulator(race_minutes=20, speed=1000), log_dir=str(d), use_claude=False,
                  strategist=Strategist(enabled=False), settings_path=d / "settings.json")
        self.assertEqual(app.set_voice({"traffic": "yes"})[0], 400)
        status, reply = app.set_voice({"traffic": False})
        self.assertEqual((status, reply["traffic"], app.traffic.calls_on), (200, False, False))
        self.assertIs(saved_traffic(d / "settings.json"), False)


if __name__ == "__main__":
    unittest.main()
