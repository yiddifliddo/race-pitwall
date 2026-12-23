"""Replays, the monitor and the AI in Le Mans Ultimate (lmu_source.live_player, model.not_driven; the idea
is CrewChief's). A replay playing is a short wait: nothing from it is counted, logged, learnt or said,
and Main shows the wait. At the monitor or in the garage screen (mInRealtime 0) no lap, fuel, wear, map
sample or practice figure is counted and no driving call is made, while the garage's own calls (the
practice data run's lines, the race brief), the pit menu read, the repeat key, the plan and the brief go
on. The AI driving the player's car: its laps are not clean ones, quietly. Live driving is as before.

Run against a stand-in for the game's shared memory (test_lmu_source.FakeGame): never a real game, and
nothing is played (the voice's say() is replaced) or written (no log folder, a temporary map folder)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import lmu_source as lmu  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.model import SourceNotReady, not_driven  # noqa: E402
from race_engineer.pitcalls import PitCalls, next_stop  # noqa: E402
from race_engineer.radio import Radio  # noqa: E402
from race_engineer.server import App, game_gone  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402
from race_engineer.traffic import Traffic  # noqa: E402

LENGTH = 6000.0
STEP_M = 60.0                # 50 m/s, a sample every 1.2 s: 100 a lap


class _EndLoop(BaseException):
    """Ends App.run_forever in a test (it only catches Exception)."""


class NotDrivenTests(unittest.TestCase):
    def test_the_words_for_each_case(self):
        class Snap:
            def __init__(self, **extra):
                self.extra = extra

        self.assertIsNone(not_driven(Snap()))                                  # a game that does not say
        self.assertIsNone(not_driven(Snap(in_realtime=True, player_control="player")))
        self.assertIsNone(not_driven(Snap(in_realtime=True, player_control="online")))
        self.assertEqual(not_driven(Snap(in_realtime=False, player_control="player")), "monitor")
        self.assertEqual(not_driven(Snap(in_realtime=False, player_control="ai")), "monitor")   # the monitor wins
        self.assertEqual(not_driven(Snap(in_realtime=True, player_control="ai")), "ai")

    def test_a_replay_is_a_short_wait(self):
        # A practice data run goes on through it (App._wait ends one only when the game is gone).
        self.assertFalse(game_gone(lmu.REPLAY))
        self.assertTrue(lmu.REPLAY.startswith("Replay playing."))


@unittest.skipUnless(sys.platform == "win32", "the game and its shared memory are Windows only")
class LmuReplayTests(unittest.TestCase):
    made = 0

    def setUp(self):
        import test_lmu_source as lmu_tests
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        LmuReplayTests.made += 1                             # a new stand-in each time (subTests make several)
        self.game = lmu_tests.FakeGame(f"RaceEngineerTest_replay_{os.getpid()}_{LmuReplayTests.made}")
        self.addCleanup(self.game.close)
        self.me, self.tele = self.game.add_car(7, b"Test Driver", b"Test Car #7", b"GT3", 2, player=True)
        self.other, _ = self.game.add_car(3, b"A Rival", b"Rival Car #8", b"GT3", 1)
        self.info = self.game.data.scoring.scoringInfo
        self.tele.mFuel, self.tele.mFuelCapacity, self.tele.mVirtualEnergy = 60.0, 100.0, 0.80
        self.tele.mFrontTireCompoundName = self.tele.mRearTireCompoundName = b"Medium"
        for w in self.tele.mWheel:
            w.mWear = 1.0
        self.game.place_car(self.me, 600.0, 3)
        self.game.place_car(self.other, 900.0, 3)
        self.src = lmu.LmuSource(cache_dir=self.tmp.name, map_name=self.game.name, web_api_port=None)
        self.addCleanup(self.src.close)
        self.et = 100.0

    def frame(self, dist, lap, *, realtime=True, control=0, garage=False):
        """The player's car at `dist` metres into lap `lap` + 1 (laps done `lap`), the other car half a lap
        on; fuel 3 L, energy 5% and tread 1% a lap from lap 4 (laps done 3); the game's last lap 120 s."""
        done = (lap - 3) + dist / LENGTH
        self.game.place_car(self.me, dist, lap, speed=0.0 if garage else 50.0)
        self.me.mInGarageStall = garage
        ahead = dist + LENGTH / 2
        self.game.place_car(self.other, ahead % LENGTH, lap + int(ahead // LENGTH), speed=50.0)
        self.tele.mFuel = 60.0 - 3.0 * done
        self.tele.mVirtualEnergy = 0.80 - 0.05 * done
        for w in self.tele.mWheel:
            w.mWear = 1.0 - 0.01 * done
        self.me.mLastLapTime = self.other.mLastLapTime = 120.0 if lap > 3 else -1.0
        self.info.mInRealtime = realtime
        self.me.mControl = control
        self.game.publish(self.et)
        self.et += STEP_M / 50.0

    def laps(self, eng, laps, **kw):
        """Laps `laps` driven whole (from the line to the line), each update through `eng`; the last state."""
        state = None
        for lap in laps:
            dist = 0.0
            while dist < LENGTH:
                self.frame(dist, lap, **kw)
                state = eng.update(self.src.poll())
                dist += STEP_M
        return state

    # -- a replay -------------------------------------------------------------------------------
    def test_a_replay_is_a_wait_and_the_same_session_comes_back(self):
        self.frame(600.0, 3)
        live = self.src.poll()
        session = self.src.session_id
        self.assertEqual((live.extra["in_realtime"], live.extra["player_control"]), (True, "player"))
        # The replay of the start: the replay drives the player's car, earlier in the session.
        self.et = 20.0
        self.frame(100.0, 0, control=lmu.CONTROL_REPLAY)
        with self.assertRaises(SourceNotReady) as got:
            self.src.poll()
        self.assertEqual(str(got.exception), lmu.REPLAY)
        self.assertEqual(self.src.session_id, session)
        # Back to the live session: the same one (the replay's clock was never taken as a restart).
        self.et = 120.0
        self.frame(1800.0, 3)
        back = self.src.poll()
        self.assertEqual(self.src.session_id, session)
        self.assertAlmostEqual(back.elapsed_s, 120.0)

    def test_the_other_signs_of_a_replay_and_no_car_yet(self):
        self.frame(600.0, 3, control=-1)                     # the player's car driven by nobody
        with self.assertRaises(SourceNotReady) as got:
            self.src.poll()
        self.assertEqual(str(got.exception), lmu.REPLAY)
        self.me.mIsPlayer = False                            # no car is the player's, every car the replay's
        self.me.mControl = self.other.mControl = lmu.CONTROL_REPLAY
        self.game.publish(self.et)
        with self.assertRaises(SourceNotReady) as got:
            self.src.poll()
        self.assertEqual(str(got.exception), lmu.REPLAY)
        self.me.mControl = self.other.mControl = 0           # no car is the player's yet: not a replay
        self.game.publish(self.et)
        with self.assertRaises(SourceNotReady) as got:
            self.src.poll()
        self.assertEqual(str(got.exception), lmu.NO_CAR)
        self.me.mIsPlayer, self.me.mControl = True, lmu.CONTROL_REMOTE   # a remote driver: live
        self.game.publish(self.et)
        self.assertEqual(self.src.poll().extra["player_control"], "online")

    def make_app(self, script):
        """An App on the stand-in game; `script(n)` sets the game before the n-th poll (and may end the
        loop). The calls handed to the voice are kept in self.said."""
        test = self

        class Scripted(lmu.LmuSource):
            n = 0

            def poll(self):
                Scripted.n += 1
                script(Scripted.n)
                return super().poll()

        app = App(lambda: Scripted(cache_dir=test.tmp.name, map_name=test.game.name, web_api_port=None),
                  log_dir=None, use_claude=False, strategist=Strategist(enabled=False), voice=False, hz=1000.0)
        self.addCleanup(app.close)
        self.said = []
        app.speaker.say = lambda text, **kw: self.said.append(str(text)) or True
        return app

    def test_replay_frames_are_not_counted_and_main_says_replay(self):
        seen = {}
        app = None

        def script(n):
            # Polls 1 to 30: live, the start of lap 4. 31 to 130: the replay of the start, the car running
            # a whole lap on more fuel. Then live again just after where the car was, and the loop ends.
            if n <= 30:
                self.frame(STEP_M * n, 3)
            elif n <= 130:
                self.frame(STEP_M * (n - 31), 0, control=lmu.CONTROL_REPLAY)
                self.tele.mFuel = 90.0
                self.game.publish(self.et)
                if n == 129:
                    seen["during"] = json.loads(app.state_json)
                    seen["engineer"] = app.engineer
            elif n <= 135:
                self.frame(STEP_M * (n - 104), 3)
            else:
                raise _EndLoop

        app = self.make_app(script)
        with self.assertRaises(_EndLoop):
            app.run_forever()
        during = seen["during"]
        self.assertEqual(during["waiting"], lmu.REPLAY)     # what Main (and the pit screen) show
        self.assertNotIn("session", during)                  # no figures from the replay on the screens
        self.assertIs(app.engineer, seen["engineer"])        # the same session went on after it
        self.assertEqual(app.engineer.lap_log, [])           # the replay's lap: never logged
        self.assertEqual(len(app.engineer.fuel.samples), 0)
        state = json.loads(app.state_json)
        self.assertNotIn("waiting", state)
        self.assertEqual(state["player"]["lap"], 4)          # the live lap, not the replay's
        self.assertLess(state["player"]["fuel_l"], 60.0)     # the live fuel, never the replay's 90 L
        self.assertEqual(self.said, [])
        # Main shows the wait's words as they are (index.html's "waiting" chip).
        page = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("$('waiting').textContent = s.waiting || '';", page)

    # -- the monitor, the garage and the AI -------------------------------------------------------
    def test_live_laps_are_counted_as_before(self):
        eng = Engineer(log_dir=None)
        state = self.laps(eng, range(3, 7))
        self.assertEqual(state["session"]["in_car"], True)
        self.assertIsNone(state["session"]["not_driven"])
        self.assertAlmostEqual(state["player"]["fuel_per_lap"], 3.0, delta=0.05)
        self.assertAlmostEqual(state["player"]["energy_per_lap"], 5.0, delta=0.1)
        self.assertEqual([(e["lap"], e["clean"], e.get("not_driven")) for e in eng.lap_log],
                         [(4, False, None), (5, True, None), (6, True, None)])   # the first lap seen: not clean
        self.assertTrue(any(len(d) for wheel in eng.tyres.samples.values() for d in wheel))   # a wear rate

    def test_laps_at_the_monitor_or_by_the_ai_count_for_nothing(self):
        for realtime, control, why in ((False, lmu.CONTROL_AI, "monitor"), (False, lmu.CONTROL_PLAYER, "monitor"),
                                       (True, lmu.CONTROL_AI, "ai")):
            with self.subTest(why=why, control=control):
                self.setUp()
                eng = Engineer(log_dir=None)
                state = self.laps(eng, range(3, 7), realtime=realtime, control=control)
                self.assertEqual(state["session"]["in_car"], realtime)
                self.assertEqual(state["session"]["not_driven"], why)
                self.assertIsNone(state["player"]["fuel_per_lap"])
                self.assertIsNone(state["player"]["energy_per_lap"])
                self.assertEqual(len(eng.fuel.samples), 0)
                self.assertEqual(len(eng.energy.samples), 0)
                self.assertEqual(list(eng.lap_times), [])
                self.assertEqual([e["clean"] for e in eng.lap_log], [False, False, False])
                self.assertEqual({e.get("not_driven") for e in eng.lap_log}, {why})
                self.assertFalse(any(len(d) for wheel in eng.tyres.samples.values() for d in wheel))   # no wear rate
                if why == "monitor":                         # nothing on the map (the AI: test_the_map_...)
                    self.assertEqual(self.src.track_outline(), [])

    def test_back_in_the_car_the_live_laps_count_again(self):
        eng = Engineer(log_dir=None)
        self.laps(eng, range(3, 5), realtime=False, control=lmu.CONTROL_AI)
        state = self.laps(eng, range(5, 8))
        self.assertAlmostEqual(state["player"]["fuel_per_lap"], 3.0, delta=0.05)
        self.assertEqual([(e["lap"], e["clean"], e.get("not_driven")) for e in eng.lap_log],
                         [(4, False, "monitor"), (5, False, "monitor"), (6, True, None), (7, True, None)])

    def test_a_lap_left_for_the_monitor_part_way_is_not_clean_and_feeds_nothing(self):
        # Laps 4 to 6 live; lap 7 a third live, a third at the monitor, a third with the AI driving: the
        # lap is not clean and is marked "monitor" (the monitor wins over the AI that came after it), it
        # gives the car's own lap times nothing, it is spoiled for the pit lane, and while at the monitor
        # the sector in progress is spoiled for the sector bests and for the crossover.
        eng = Engineer(log_dir=None)
        state = self.laps(eng, range(3, 6))
        pid = state["player"]["id"]
        seen_monitor = False
        dist = 0.0
        while dist < LENGTH:
            third = int(3 * dist / LENGTH)
            kw = {} if third == 0 else {"realtime": False, "control": lmu.CONTROL_AI} if third == 1 \
                else {"control": lmu.CONTROL_AI}
            self.frame(dist, 6, **kw)
            eng.update(self.src.poll())
            if dist == 0.0:
                times = len(eng.rival_laps.laps(pid))          # lap 6's time taken (a live lap)
            if third == 1 and not seen_monitor:
                seen_monitor = True
                self.assertTrue(eng.sectors._bad)
                self.assertTrue(eng.crossover._cars[pid].dirty[1])
            dist += STEP_M
        self.frame(0.0, 7)
        eng.update(self.src.poll())
        self.assertEqual([(e["lap"], e["clean"], e.get("not_driven")) for e in eng.lap_log][-2:],
                         [(6, True, None), (7, False, "monitor")])
        self.assertEqual(len(eng.rival_laps.laps(pid)), times)    # lap 7's time not taken as the car's pace
        self.assertIn(7, eng._spoiled_laps)

    def test_an_out_lap_driven_at_the_monitor_is_no_cold_tyre_figure(self):
        eng = Engineer(log_dir=None)
        for why, out in (("ai", None), ("monitor", None), (None, 90.0)):
            with self.subTest(why=why):
                eng._cold = cold = {"key": ("set", 2), "exit": 0.1, "out": None, "laps": []}
                eng._cold_lap(type("S", (), {"extra": {}})(), None, cold, 1,
                              {"clean": False, "pitted": True, "not_driven": why}, (30.0, 40.0, 50.0))
                self.assertEqual(cold["out"], out)
                self.assertIs(eng._cold, None if out is None else cold)

    def test_a_moment_at_the_monitor_drops_the_lap_on_the_map(self):
        # Lap 4 has one sample at the monitor half way round: it is not drawn (it was not seen whole);
        # lap 5, live the whole way, is.
        self.other.mInGarageStall = True                     # the other car in its garage: only the player draws
        steps = int(LENGTH / 10.0)
        for lap in (3, 4, 5):                                # (a lap is drawn a little after its line)
            for i in range(steps):
                self.frame(10.0 * i, lap, realtime=not (lap == 4 and i == steps // 2))
                self.src.poll()
        self.assertFalse(self.src.track_extra()["complete"])
        for i in range(steps):
            self.frame(10.0 * i, 6)
            self.src.poll()
        self.assertTrue(self.src.track_extra()["complete"])

    def test_the_map_is_drawn_live_never_at_the_monitor_nor_from_the_ai(self):
        def drive(**kw):
            self.other.mInGarageStall = True                 # the other car in its garage: only the player draws
            for lap in (3, 4, 5):
                for i in range(int(LENGTH / 10.0)):
                    self.frame(10.0 * i, lap, **kw)
                    self.src.poll()

        for realtime, control in ((False, 0), (False, lmu.CONTROL_AI), (True, lmu.CONTROL_AI)):
            with self.subTest(realtime=realtime, control=control):
                self.setUp()
                drive(realtime=realtime, control=control)
                self.assertFalse(self.src.track_extra()["complete"])
                self.assertEqual(self.src.track_outline(), [])
        self.setUp()                                         # live: drawn
        drive()
        self.assertTrue(self.src.track_extra()["complete"])

    def test_no_driving_call_at_the_monitor_but_the_garage_and_the_repeat_key_go_on(self):
        def script_for(realtime):
            def script(n):
                lap, i = divmod(n - 1, int(LENGTH / STEP_M))
                if lap >= 4:
                    raise _EndLoop
                self.frame(STEP_M * i, 3 + lap, realtime=realtime, control=0 if realtime else lmu.CONTROL_AI)
            return script

        live = self.make_app(script_for(True))
        with self.assertRaises(_EndLoop):
            live.run_forever()
        live_said = list(self.said)
        self.assertTrue(any(w.startswith("Lap ") for w in live_said), live_said)   # live: the lap calls as before

        self.setUp()
        away = self.make_app(script_for(False))
        with self.assertRaises(_EndLoop):
            away.run_forever()
        self.assertEqual(self.said, [])                      # at the monitor: not one call
        self.assertIs(json.loads(away.state_json)["session"]["in_car"], False)
        done, words = away.key_action("repeat")              # the repeat key still answers
        self.assertTrue(words)
        self.assertEqual(self.said, [words])

    def test_the_garage_at_the_monitor_keeps_the_pit_menu_and_the_pre_race_calls(self):
        class Api:                                           # the game's web API as read (GET only)
            def values(self):
                return {"pit_menu": {"fuel_ratio": 0.92, "fuel_ratio_max": 1.2, "energy_target_pct": 80.0,
                                     "fuel_item": False}, "new_tyres": 12}

            def set_fast(self, fast):
                pass

            def clear(self):
                pass

            def close(self):
                pass

        self.src._api = Api()
        self.frame(0.0, 0, realtime=False, garage=True)
        snap = self.src.poll()
        self.assertEqual((snap.extra["in_realtime"], snap.extra["fuel_ratio_set"], snap.extra["new_tyres_left"]),
                         (False, 0.92, 12))
        state = Engineer(log_dir=None).update(snap)
        self.assertIs(state["session"]["in_car"], False)
        self.assertTrue(state["player"]["in_pit"])


def call_state(*, in_car, in_pit, t=100.0, brief=None, lines=None, lap=3, until=None):
    """A state with the data run's lines, the race brief, and a stop `until` laps away."""
    state = {"session": {"elapsed_s": t, "finished": False, "time_left_s": 1800.0, "in_car": in_car},
             "player": {"id": 1, "lap": lap, "in_pit": in_pit},
             "cars": [{"id": 1, "frac": 0.2}], "plans": [], "call": {}, "guide": None, "tyres": None,
             "race_brief": brief, "data_run_calls": lines}
    state["next_stop"] = next_stop(state)
    if until is not None:
        state["next_stop"].update(phase="run", laps_until=until, lap=lap + until, take=None)
    return state


class CallTests(unittest.TestCase):
    START = "Practice data run, 60 minutes. Virtual energy 50 percent, 16 laps. Fuel ratio 0.99."
    LINES = {"n": 1, "note": None, "lines": [{"key": "datarun_start", "text": START, "at_s": 99.0}]}

    def hear(self, calls, updates=12, t=100.0, **kw):
        said = []
        for i in range(updates):
            said += calls.update(call_state(t=t + i * 0.5, **kw))
        return said

    def test_in_the_garage_at_the_monitor_the_pre_race_lines_are_said(self):
        self.assertEqual(self.hear(PitCalls(), in_car=False, in_pit=True, lines=self.LINES), [self.START])

    def test_on_track_at_the_monitor_no_driving_call(self):
        self.assertEqual(self.hear(PitCalls(), in_car=False, in_pit=False, until=5), [])
        # The same stop in the car: "Box in 5 laps." as before.
        said = self.hear(PitCalls(), in_car=True, in_pit=False, until=5)
        self.assertTrue(said and said[0].startswith("Box in 5 laps"), said)

    def test_no_cold_tyre_call_at_the_monitor_but_said_back_in_the_car(self):
        from test_radio import car, said, snap, state

        def at(t, in_car):
            s = state(t)
            s["session"]["in_car"] = in_car
            return s

        cold = [84.3, 88.9, 50.0, 75.6]
        r = Radio()
        r.update(snap(100, [car(1, 0.9, in_pit=True)], temps=[40] * 4), at(100, False), [])
        r.update(snap(101, [car(1, 0.95)], temps=cold), at(101, False), [])       # out, at the monitor
        self.assertEqual(said(r), [])
        r.update(snap(102, [car(1, 0.96)], temps=cold), at(102, True), [])        # back in the car
        self.assertEqual(said(r), ["Tyres are cold. Rear left 50 degrees. Take care."])

    def test_traffic_is_quiet_at_the_monitor(self):
        class Me:
            in_pit = False

        class Snap:
            finished = False
            extra = {}

        self.assertEqual(Traffic._quiet(Snap(), {"session": {"in_car": False}, "player": {}}, Me()), "monitor")
        self.assertIsNone(Traffic._quiet(Snap(), {"session": {"in_car": True}, "player": {}}, Me()))
        self.assertIsNone(Traffic._quiet(Snap(), {"session": {"in_car": None}, "player": {}}, Me()))


if __name__ == "__main__":
    unittest.main()
