"""The pit limiter (limiter.py): the two reminders, the 30 s rule, the calls, Main and the readers.

No game, no server, no sound: the watch is fed made-up limiter states, PitCalls made-up states, the
Engineer made-up snapshots, and the iRacing reader the test stand-in for its shared memory.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import limiter
from race_engineer.engineer import Engineer
from race_engineer.limiter import EXIT_DELAY_S, OFF_WORDS, ON_WORDS, REPEAT_S, LimiterWatch, limiter_state
from race_engineer.model import CarSnap, Snapshot
from race_engineer.pitcalls import PitCalls, next_stop
from race_engineer.simulator import Simulator
from race_engineer.voice import LIVE_STALE_S

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "race_engineer" / "web"


def lim(on=False, available=True, live=True, near_pits=False, speed=60.0, in_pit=False):
    """state["limiter"] as the engineer gives it."""
    return limiter_state({"available": available, "on": on, "live": live, "near_pits": near_pits}, in_pit, speed)


class Driver:
    """Drives the watch: each step is one update, `dt` seconds after the last."""

    def __init__(self, watch=None, t=100.0):
        self.w, self.t, self.said = watch or LimiterWatch(), t, []

    def step(self, in_pit, dt=0.5, **kw):
        self.t += dt
        words = self.w.update(self.t, in_pit, lim(in_pit=in_pit, **kw))
        if words:
            self.said.append((round(self.t, 2), words))
        return words

    def run(self, seconds, in_pit, dt=0.5, **kw):
        out = []
        for _ in range(round(seconds / dt)):
            w = self.step(in_pit, dt, **kw)
            if w:
                out.append(w)
        return out


class PitEntryTests(unittest.TestCase):
    def test_into_the_pit_lane_with_it_off_is_limiter_at_once(self):
        d = Driver()
        self.assertEqual(d.run(10, False), [])
        self.assertEqual(d.step(True), ON_WORDS)                # the update the car comes in: at once
        self.assertEqual(ON_WORDS, "Limiter.")
        self.assertEqual(d.run(20, True), [])                   # once: not again while in the lane

    def test_into_the_pit_lane_with_it_on_is_nothing(self):
        d = Driver()
        d.run(5, False, on=True)
        self.assertIsNone(d.step(True, on=True))
        self.assertEqual(d.said, [])

    def test_switched_on_only_after_the_entry_is_still_called_once(self):
        d = Driver()
        d.run(5, False)
        self.assertEqual(d.step(True), ON_WORDS)
        self.assertEqual(d.run(10, True, on=True), [])

    def test_a_car_put_back_in_the_garage_or_towed_is_not_driving_in(self):
        d = Driver()
        d.run(5, False)
        self.assertIsNone(d.step(True, speed=0.0))              # standing still at the "entry": a teleport
        self.assertIsNone(d.step(True, speed=None))
        self.assertEqual(d.said, [])

    def test_the_first_look_in_the_pit_lane_is_no_entry(self):
        d = Driver()
        self.assertIsNone(d.step(True))                         # the session starts in the pits
        self.assertEqual(d.run(10, True), [])

    def test_never_when_not_driven_live_nor_for_a_car_without_one(self):
        for kw in ({"live": False}, {"available": False}):
            d = Driver()
            d.run(5, False, **kw)
            self.assertIsNone(d.step(True, **kw), kw)
        w = LimiterWatch()                                      # a game that gives no limiter at all
        self.assertIsNone(w.update(1.0, False, None))
        self.assertIsNone(w.update(2.0, True, None))

    def test_going_live_inside_the_pit_lane_is_no_entry(self):
        d = Driver()
        d.run(5, False, live=False)                             # at the monitor ...
        d.step(True, live=False)                                # ... the car goes into the pits ...
        self.assertIsNone(d.step(True))                         # ... and the driver takes it: no edge seen
        self.assertEqual(d.said, [])


class PitExitTests(unittest.TestCase):
    def out_of_the_pits(self, d, **kw):
        d.run(5, True, on=True)
        self.assertIsNone(d.step(False, on=True, **kw))         # the exit itself: nothing yet

    def test_still_on_after_the_exit_is_limiter_off_two_seconds_later(self):
        d = Driver()
        self.out_of_the_pits(d)
        exit_t = d.t
        self.assertEqual(d.run(EXIT_DELAY_S - 0.5, False, on=True), [])
        self.assertEqual(d.step(False, on=True), OFF_WORDS)
        self.assertEqual(OFF_WORDS, "Limiter off.")
        self.assertAlmostEqual(d.said[0][0] - exit_t, EXIT_DELAY_S)
        self.assertEqual(d.run(60, False, on=True), [])         # once for the exit, however long it stays on

    def test_switched_off_in_time_is_nothing(self):
        d = Driver()
        self.out_of_the_pits(d)
        d.step(False, on=True)
        d.step(False, on=False)                                 # off a second after the exit
        self.assertEqual(d.run(10, False, on=True), [])         # (on again later on the track: not an exit)
        self.assertEqual(d.said, [])

    def test_back_into_the_pit_lane_before_it_is_due_is_nothing(self):
        d = Driver()
        self.out_of_the_pits(d)
        d.step(True, on=True)                                   # the lane flickers back at the exit line
        self.assertEqual(d.run(10, True, on=True), [])
        self.assertEqual(d.said, [])

    def test_off_when_it_leaves_the_pits_is_nothing(self):
        d = Driver()
        d.run(5, True, on=True)
        d.step(False, on=False)
        self.assertEqual(d.run(10, False, on=True), [])

    def test_on_the_approach_to_the_pits_it_waits_until_past_it(self):
        # iRacing: at some tracks the pit exit runs straight into the pit approach zone.
        d = Driver()
        self.out_of_the_pits(d, near_pits=True)
        self.assertEqual(d.run(5, False, on=True, near_pits=True), [])
        self.assertEqual(d.step(False, on=True), OFF_WORDS)

    def test_the_driver_leaving_the_car_drops_it(self):
        d = Driver()
        self.out_of_the_pits(d)
        d.step(False, on=True, live=False)                      # back to the monitor
        self.assertEqual(d.run(10, False, on=True), [])
        self.assertEqual(d.said, [])


class ThirtySecondTests(unittest.TestCase):
    def test_limiter_at_most_once_in_thirty_seconds(self):
        d = Driver()
        d.run(2, False)
        self.assertEqual(d.step(True), ON_WORDS)
        first = d.t
        d.run(2, True)
        d.run(3, False)
        self.assertIsNone(d.step(True))                         # in again 5.5 s later with it off: not again
        d.run(2, True)
        d.run(first + REPEAT_S - d.t - 0.5, False)
        self.assertEqual(d.step(True), ON_WORDS)                # 30 s on: said again
        self.assertAlmostEqual(d.t - first, REPEAT_S)

    def test_limiter_off_at_most_once_in_thirty_seconds_then_said_if_still_on(self):
        d = Driver()
        d.run(2, True, on=True)
        d.step(False, on=True)
        self.assertEqual(d.run(EXIT_DELAY_S, False, on=True), [OFF_WORDS])
        first = d.said[0][0]
        d.run(2, True, on=True)                                 # straight back through the pits
        d.step(False, on=True)
        self.assertEqual(d.run(first + REPEAT_S - d.t - 0.5, False, on=True), [])   # held by the 30 s
        self.assertEqual(d.step(False, on=True), OFF_WORDS)     # said once they have passed, still on
        self.assertAlmostEqual(d.said[1][0] - first, REPEAT_S)

    def test_the_two_calls_have_a_clock_each(self):
        # A drive-through: "Limiter." at the entry, out 20 s later with it on: "Limiter off." is not
        # held back by the entry's call.
        d = Driver()
        d.run(2, False)
        self.assertEqual(d.step(True), ON_WORDS)
        d.run(20, True, on=True)
        d.step(False, on=True)
        self.assertEqual(d.run(EXIT_DELAY_S, False, on=True), [OFF_WORDS])
        self.assertLess(d.said[1][0] - d.said[0][0], REPEAT_S)

    def test_a_clock_gone_back_is_a_new_session(self):
        w = LimiterWatch()
        w.update(500.0, False, lim())
        self.assertEqual(w.update(500.5, True, lim(in_pit=True)), ON_WORDS)
        w.update(10.0, False, lim())
        self.assertEqual(w.update(10.5, True, lim(in_pit=True)), ON_WORDS)


class StateTests(unittest.TestCase):
    def test_the_state_and_when_main_shows_it(self):
        self.assertIsNone(limiter_state(None, True, 50.0))
        s = limiter_state({"available": True, "on": False, "live": True}, True, 61.6)
        self.assertEqual(s, {"available": True, "on": False, "live": True, "near_pits": False, "in_pit": True,
                             "speed_kph": 62, "show": True})
        self.assertFalse(limiter_state({"available": True, "on": True, "live": True}, False, 200.0)["show"])
        self.assertFalse(limiter_state({"available": False, "on": False, "live": True}, True, 50.0)["show"])
        self.assertFalse(limiter_state({"available": True, "on": True, "live": False}, True, 50.0)["show"])
        # Only True is true: a figure the source could not read is not "on".
        self.assertEqual(limiter.facts({"available": 1, "on": None, "live": "yes"}),
                         {"available": False, "on": False, "live": False, "near_pits": False})


def make_state(t, in_pit, on, lap=7, finished=False, next_lap=20, live=True):
    plan = {"id": "A", "key": "long", "name": "Run long", "stop_count": 1, "tyre_risk": False,
            "stops": [{"lap": next_lap, "add_l": 40.0, "energy_to_pct": None, "new_tyres": False, "est_stop_s": 60}]}
    state = {"session": {"elapsed_s": t, "finished": finished, "race": True},
             "player": {"id": 1, "lap": lap, "in_pit": in_pit}, "cars": [{"id": 1, "frac": 0.95}],
             "plans": [plan], "call": {"recommended": "A"}, "guide": None,
             "tyres": {"laps_left": None, "worst_wheel": None, "sets_used": 1, "failed": [], "punctured": []},
             "limiter": lim(on=on, in_pit=in_pit, live=live)}
    state["next_stop"] = next_stop(state)
    return state


class CallTests(unittest.TestCase):
    def test_limiter_is_an_urgent_pit_call_said_at_once_and_never_late(self):
        calls = PitCalls()
        self.assertEqual(calls.update(make_state(100.0, False, False)), [])
        said = calls.update(make_state(100.5, True, False))
        self.assertEqual(said, ["Limiter."])
        self.assertTrue(said[0].urgent)
        self.assertEqual(said[0].stale_s, LIVE_STALE_S)
        self.assertEqual(calls.update(make_state(101.0, True, True)), [])

    def test_limiter_off_after_the_exit(self):
        calls, said = PitCalls(), []
        for i in range(6):
            said += calls.update(make_state(100.0 + i * 0.5, True, True, lap=8))
        for i in range(1, 8):
            said += calls.update(make_state(103.0 + i * 0.5, False, True, lap=8))
        self.assertEqual(said, ["Limiter off."])
        self.assertTrue(said[0].urgent)

    def test_it_goes_ahead_of_an_info_call(self):
        # The rest of the update is told the voice is taken, so an info call due then waits for the
        # next free moment (never queued behind the limiter); with nothing to say, it is told as given.
        calls, seen = PitCalls(), []
        real = calls._update

        def spy(state, voice_free, speaker_free):
            seen.append((voice_free, speaker_free))
            return real(state, voice_free, speaker_free)

        calls._update = spy
        calls.update(make_state(100.0, False, False), voice_free=True, speaker_free=True)
        said = calls.update(make_state(100.5, True, False), voice_free=True, speaker_free=True)
        self.assertEqual(said[0], "Limiter.")
        self.assertTrue(all(c.urgent for c in said))
        self.assertEqual(seen, [(True, True), (False, False)])
        # "Limiter off." on the track, 2 s after the exit: the rest of that update waits too.
        calls.update(make_state(101.0, True, True), voice_free=True, speaker_free=True)
        seen.clear()
        said = []
        for i in range(1, 7):
            said += calls.update(make_state(101.0 + i * 0.5, False, True), voice_free=True, speaker_free=True)
        self.assertEqual(said, ["Limiter off."])
        self.assertEqual(seen, [(True, True)] * 4 + [(False, False), (True, True)])

    def test_nothing_after_the_flag_or_when_not_live(self):
        calls = PitCalls()
        calls.update(make_state(100.0, False, False, finished=True))
        self.assertEqual(calls.update(make_state(100.5, True, False, finished=True)), [])
        calls = PitCalls()
        calls.update(make_state(100.0, False, False, live=False))
        self.assertEqual(calls.update(make_state(100.5, True, False, live=False)), [])

    def test_the_radio_log_records_it(self):
        calls = PitCalls()
        calls.update(make_state(100.0, False, False))
        said = calls.update(make_state(100.5, True, False))
        self.assertIsNotNone(said[0].cid)
        self.assertEqual(said[0].figures["limiter_on"], False)


class EngineerTests(unittest.TestCase):
    def snap(self, t, in_pit, on, speed=60.0, extra=True):
        me = CarSnap(id=1, number="7", driver="Test Driver", cls="LMGT3", place=1, laps=3, lap_frac=0.97,
                     x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit, last_lap_s=100.0, best_lap_s=100.0)
        ex = {"game": "lmu"}
        if extra:
            ex["limiter"] = {"available": True, "on": on, "live": True}
        return Snapshot(elapsed_s=t, time_left_s=3000.0, flag="green", yellow_sectors=[False] * 3, cars=[me],
                        player_id=1, fuel_l=50.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring",
                        track_length_m=5000.0, finished=False, tyre_tread_pct=[90.0] * 4, tyre_compound="Medium",
                        extra=ex)

    def test_the_engineer_gives_it_and_the_calls_follow(self):
        eng, calls = Engineer(log_dir=None), PitCalls()
        st = eng.update(self.snap(100.0, False, False, speed=250.0))
        self.assertEqual((st["limiter"]["show"], st["limiter"]["on"]), (False, False))
        self.assertEqual(calls.update(st), [])
        st = eng.update(self.snap(100.5, True, False))
        self.assertEqual((st["limiter"]["show"], st["limiter"]["in_pit"], st["limiter"]["speed_kph"]), (True, True, 60))
        self.assertIn("Limiter.", calls.update(st))

    def test_none_when_the_game_gives_none(self):
        st = Engineer(log_dir=None).update(self.snap(100.0, True, False, extra=False))
        self.assertIsNone(st["limiter"])


class SimulatorTests(unittest.TestCase):
    def test_the_simulated_driver_has_it_on_in_the_pit_lane_and_nothing_is_said(self):
        sim = Simulator(race_minutes=30, seed=3)
        eng, calls, said, shown = Engineer(log_dir=None), PitCalls(), [], set()
        while not sim.finished:
            sim.step(0.5)
            snap = sim.snapshot()
            self.assertEqual(snap.extra["limiter"]["on"], next(c for c in snap.cars if c.id == snap.player_id).in_pit)
            state = eng.update(snap)
            if state["limiter"]["show"]:
                shown.add(state["limiter"]["on"])
            said += calls.update(state)
            sim.follow(eng.orders)
        self.assertEqual(shown, {True})                          # shown in the pit lane, always on
        self.assertFalse(any("Limiter" in w for w in said))


@unittest.skipUnless(sys.platform == "win32", "iRacing and its shared memory are Windows only")
class IracingTests(unittest.TestCase):
    def setUp(self):
        import test_iracing_source as t
        from race_engineer import iracing_source as ir
        self.t, self.ir = t, ir
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def make(self, with_var=True, track_type="road course"):
        t = self.t
        variables = t.VARS + ([("EngineWarnings", 3, 1)] if with_var else [])
        game = t.FakeIracing(f"RaceEngineerTest_iRacingLimiter_{os.getpid()}_{id(self)}_{with_var}_{track_type.replace(' ', '_')}",
                             variables=variables)
        self.addCleanup(game.close)
        doc = t.session_doc([t.driver(7, "Test Driver", 42)])
        doc["WeekendInfo"]["TrackType"] = track_type
        game.set_info(t.to_yaml(doc))
        game.values.update(SessionTime=500.0, SessionNum=2, SessionState=4, SessionFlags=0x4, SessionUniqueID=1,
                           SessionTimeRemain=3100.0, PlayerCarIdx=7, IsOnTrack=True, FuelLevel=60.0, Speed=20.0,
                           PlayerTrackSurface=3)
        game.set_car(7, laps=3, pct=0.5, surface=3, pit=False)
        src = self.ir.IracingSource(cache_dir=self.tmp.name, map_name=game.name)
        return game, src

    def test_the_pit_speed_limiter_bit_and_the_guards(self):
        game, src = self.make()
        game.publish(SessionTime=500.0, EngineWarnings=0x10 | 0x01)     # the limiter, and a water warning
        self.assertEqual(src.poll().extra["limiter"], {"available": True, "on": True, "live": True, "near_pits": False})
        game.publish(SessionTime=501.0, EngineWarnings=0x01, PlayerTrackSurface=2, IsOnTrack=False)
        self.assertEqual(src.poll().extra["limiter"], {"available": True, "on": False, "live": False, "near_pits": True})

    def test_no_limiter_on_an_oval_nor_from_a_build_without_the_variable(self):
        for kind in ("short oval", "super speedway", "dirt oval"):
            game, src = self.make(track_type=kind)
            game.publish(SessionTime=500.0, EngineWarnings=0x10)
            self.assertFalse(src.poll().extra["limiter"]["available"], kind)
        game, src = self.make(track_type="dirt road")
        game.publish(SessionTime=500.0, EngineWarnings=0x10)
        self.assertTrue(src.poll().extra["limiter"]["available"])
        game, src = self.make(with_var=False)
        game.publish(SessionTime=500.0)
        self.assertNotIn("limiter", src.poll().extra)


@unittest.skipUnless(sys.platform == "win32", "the game and its shared memory are Windows only")
class LmuTests(unittest.TestCase):
    def setUp(self):
        import test_lmu_source as t
        from race_engineer import lmu_source as lmu
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = t.FakeGame(f"RaceEngineerTest_LmuLimiter_{os.getpid()}_{id(self)}")
        self.addCleanup(self.game.close)
        self.me, self.tele = self.game.add_car(7, b"Test Driver", b"Test Car #7", b"GT3", 1, player=True)
        self.tele.mFuel, self.tele.mFuelCapacity = 60.0, 100.0
        self.game.place_car(self.me, 600.0, 3)
        self.src = lmu.LmuSource(cache_dir=self.tmp.name, map_name=self.game.name, web_api_port=None)

    def poll(self, et):
        self.game.publish(et)
        return self.src.poll().extra["limiter"]

    def test_the_limiter_its_availability_and_live_driving(self):
        info = self.game.data.scoring.scoringInfo
        info.mInRealtime = True
        self.tele.mSpeedLimiter, self.tele.mSpeedLimiterAvailable = 1, 1
        self.assertEqual(self.poll(500.0), {"available": True, "on": True, "live": True})
        self.tele.mSpeedLimiter = 0
        self.assertEqual(self.poll(501.0), {"available": True, "on": False, "live": True})
        info.mInRealtime = False                                 # at the monitor
        self.assertFalse(self.poll(502.0)["live"])
        info.mInRealtime, self.me.mControl = True, 1             # the AI has the car
        self.assertFalse(self.poll(503.0)["live"])
        self.me.mControl, self.tele.mSpeedLimiterAvailable = 0, 0
        self.assertEqual(self.poll(504.0), {"available": False, "on": False, "live": True})


class SourceTextTests(unittest.TestCase):
    """What the readers read, and what Main shows, as written."""

    @classmethod
    def setUpClass(cls):
        cls.main = (WEB / "index.html").read_text(encoding="utf-8")


    def test_main_shows_it_small_in_the_pit_lane_only(self):
        self.assertIn('<span class="chip" id="h-lim" style="display:none"', self.main)
        self.assertIn("drawLimiter(s.limiter);", self.main)
        fn = self.main[self.main.index("function drawLimiter"):]
        fn = fn[:fn.index("\n}\n") if "\n}\n" in fn else fn.index("\r\n}\r\n")]
        self.assertIn("show = !!(lim && lim.show)", fn)
        self.assertIn("'Limiter on' : 'LIMITER OFF'", fn)
        self.assertIn("lim.on ? 'good' : 'crit'", fn)

    def test_crewchief_is_credited(self):
        doc = (ROOT / "docs" / "LE-MANS-ULTIMATE.md").read_text(encoding="utf-8")
        part = next(line for line in doc.splitlines() if "mSpeedLimiter" in line)
        self.assertIn("CrewChief", part)


if __name__ == "__main__":
    unittest.main()
