"""Penalties (race_engineer/penalties.py): read from both games, tracked, logged, said and shown."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import iracing_source, lmu_source as lmu  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.penalties import PenaltyTracker, penalty_words, short_words  # noqa: E402
from race_engineer.pitcalls import PitCalls  # noqa: E402
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402


def snap(t, n=None, kind=None, reason=None, stop_s=None):
    extra = {} if n is None else {"penalties": n, "penalty_kind": kind, "penalty_reason": reason,
                                  "penalty_stop_s": stop_s}
    return SimpleNamespace(elapsed_s=t, extra=extra)


CAR = SimpleNamespace(in_pit=False)
PIT = SimpleNamespace(in_pit=True)


class WordsTests(unittest.TestCase):
    def test_words(self):
        self.assertEqual(penalty_words("drive-through", "Speeding"), "Drive-through penalty for speeding.")
        self.assertEqual(penalty_words("stop-go", "Track Limits", 10.0), "Stop-and-go penalty, 10 seconds for track limits.")
        self.assertEqual(penalty_words("black flag"), "Black flag.")
        self.assertEqual(penalty_words(None), "Penalty.")
        self.assertEqual(short_words("drive-through"), "Drive-through.")
        self.assertEqual(short_words(None), "Penalty.")


class TrackerTests(unittest.TestCase):
    def test_nothing_known_without_a_count(self):
        t = PenaltyTracker()
        t.update(snap(10), CAR, 1)
        self.assertIsNone(t.state(1))

    def test_given_then_served_in_the_pit_lane(self):
        t = PenaltyTracker()
        t.update(snap(10, 0), CAR, 1)
        self.assertEqual(t.state(1)["outstanding"], 0)
        t.update(snap(200, 1, "drive-through", "Speeding"), CAR, 2)
        st = t.state(3)
        self.assertEqual((st["outstanding"], st["kind"], st["since_lap"], st["laps_since"]), (1, "drive-through", 2, 1))
        self.assertEqual(st["words"], "Drive-through penalty for speeding.")
        self.assertEqual(t.lap_fields(), {"penalties_given": 1, "penalty_served": False, "penalties_outstanding": 1})
        t.update(snap(340, 1, "drive-through", "Speeding"), PIT, 3)
        t.update(snap(356, 0), CAR, 3)
        ev = t.state(3)["events"][0]
        self.assertEqual((ev["how"], ev["served_lap"]), ("served", 3))
        self.assertIsNone(t.current())
        self.assertEqual(t.lap_fields(), {"penalties_given": 0, "penalty_served": True, "penalties_outstanding": 0})

    def test_cleared_without_the_pit_lane(self):
        t = PenaltyTracker()
        t.update(snap(10, 1), CAR, 1)
        t.update(snap(100, 0), CAR, 2)
        self.assertEqual(t.state(2)["events"][0]["how"], "cleared")

    def test_kind_arriving_after_the_count(self):
        t = PenaltyTracker()
        t.update(snap(10, 1), CAR, 1)
        t.update(snap(11, 1, "stop-go", "Track Limits", 10.0), CAR, 1)
        self.assertEqual(t.state(1)["words"], "Stop-and-go penalty, 10 seconds for track limits.")


class CallTests(unittest.TestCase):
    def state(self, t, lap, pen, in_pit=False):
        return {"session": {"elapsed_s": t, "race": True, "finished": False},
                "player": {"id": 1, "lap": lap, "laps_done": lap - 1, "in_pit": in_pit},
                "cars": [{"id": 1, "frac": 0.5, "pit_stops": 0}], "penalty": pen}

    def test_the_whole_story(self):
        tr, calls, heard, t = PenaltyTracker(), PitCalls(), [], [0.0]

        def at(lap, n, in_pit=False, kind="drive-through"):
            for _ in range(2):
                t[0] += 3
                tr.update(snap(t[0], n, kind if n else None, "Speeding" if n else None),
                          SimpleNamespace(in_pit=in_pit), lap)
                heard.extend((lap, c, c.urgent) for c in calls.update(self.state(t[0], lap, tr.state(lap), in_pit)))

        at(2, 0)
        at(2, 1)
        at(3, 1)
        at(4, 1)
        at(4, 1, in_pit=True)
        at(4, 0, in_pit=True)
        at(5, 0)
        self.assertEqual(heard, [
            (2, "Drive-through penalty for speeding. Box this lap to serve it.", True),
            (3, "Drive-through. Box this lap.", True),
            (4, "Drive-through. Box this lap.", True),
            (5, "Penalty served.", True)])


class GameTests(unittest.TestCase):
    def test_lmu_results_lines_by_car_id(self):
        text = ('<Penalty Driver="A" ID="29" Penalty="Drive Thru" Time="0" Laps="0" Reason="Speeding" et="200.1">'
                'A received Drive Thru penalty</Penalty><Penalty et="356.9">A served 1st Drive Thru penalty</Penalty>'
                '<Penalty Driver="B" ID="7" Penalty="Stop/Go" Time="10" Laps="0" Reason="Track Limits" et="9">')
        self.assertEqual(lmu.parse_penalties(text, 29), [("drive-through", "Speeding", None)])
        self.assertEqual(lmu.parse_penalties(text, 7), [("stop-go", "Track Limits", 10.0)])
        self.assertEqual(lmu.parse_penalties(text, 3), [])
        self.assertEqual(lmu.parse_penalties("", 3), [])

    @unittest.skipUnless(sys.platform == "win32", "Windows shared memory")
    def test_lmu_count_and_stream_reach_the_snapshot(self):
        import test_lmu_source as lmu_tests
        game = lmu_tests.FakeGame(f"RaceEngineerTest_pen_{os.getpid()}_{id(self)}")
        self.addCleanup(game.close)
        me, tele = game.add_car(7, b"Test Driver", b"Car #7", b"GT3", 1, player=True)
        tele.mFuel, tele.mFuelCapacity = 60.0, 100.0
        game.place_car(me, 600.0, 3)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src = lmu.LmuSource(cache_dir=tmp.name, map_name=game.name, web_api_port=None)
        self.addCleanup(src.close)
        game.publish(500.0)
        s = src.poll()
        self.assertEqual((s.extra["penalties"], s.extra["penalty_kind"]), (0, None))
        me.mNumPenalties = 1
        line = b'<Penalty Driver="x" ID="7" Penalty="Drive Thru" Time="0" Laps="0" Reason="Speeding" et="501">'
        game.data.scoring.scoringStream = line
        game.data.scoring.scoringStreamSize = len(line)
        game.publish(501.0)
        s = src.poll()
        self.assertEqual((s.extra["penalties"], s.extra["penalty_kind"], s.extra["penalty_reason"]),
                         (1, "drive-through", "Speeding"))
        game.data.scoring.scoringStreamSize = 0          # the next update adds nothing: the kind is kept
        game.publish(502.0)
        self.assertEqual(src.poll().extra["penalty_kind"], "drive-through")
        me.mNumPenalties = 0
        game.publish(503.0)
        self.assertEqual((src.poll().extra["penalties"], src.poll().extra["penalty_kind"]), (0, None))

    def test_iracing_black_flag(self):
        class V:
            def __init__(self, flags):
                self.flags = flags

            def has(self, name):
                return self.flags is not None

            def array(self, name, n, default):
                return list(self.flags[:n]) + [default] * (n - len(self.flags))

        self.assertEqual(iracing_source.black_flag(V(None), 2), {"penalties": None})
        self.assertEqual(iracing_source.black_flag(V([0, 0, 0x00010004]), 2)["penalties"], 1)
        self.assertEqual(iracing_source.black_flag(V([0, 0, 0x4]), 2)["penalties"], 0)
        self.assertEqual(iracing_source.black_flag(V([0x00010000]), 2)["penalties"], 0)


class EngineerTests(unittest.TestCase):
    def test_state_and_lap_log(self):
        sim = Simulator(race_minutes=20, speed=1000)
        eng = Engineer(strategist=Strategist(enabled=False), log_dir=tempfile.mkdtemp())
        given = None
        for i in range(60000):
            s = sim.poll()
            me = next(c for c in s.cars if c.id == s.player_id)
            if given is None and me.laps >= 2:
                given = me.laps
            n = 1 if given is not None and me.laps < given + 2 else 0
            s.extra.update(penalties=n, penalty_kind="drive-through" if n else None,
                           penalty_reason="Speeding" if n else None)
            st = eng.update(s)
            if given is not None and me.laps >= given + 3:
                break
        pen = st["penalty"]
        self.assertEqual(pen["outstanding"], 0)
        self.assertEqual(len(pen["events"]), 1)
        self.assertEqual(pen["events"][0]["how"], "cleared")     # the demo car never went down the pit lane for it
        rows = {r["lap"]: r for r in eng.lap_log}
        self.assertEqual(rows[given + 1]["penalties_given"], 1)
        self.assertEqual(rows[given + 1]["penalties_outstanding"], 1)

    def test_none_from_the_simulator(self):
        sim = Simulator(race_minutes=20, speed=1000)
        eng = Engineer(strategist=Strategist(enabled=False), log_dir=tempfile.mkdtemp())
        self.assertIsNone(eng.update(sim.poll())["penalty"])


if __name__ == "__main__":
    unittest.main()
