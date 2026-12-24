"""The lap after the clock in Le Mans Ultimate's practice, qualifying and warm-up.

As the practice or qualifying clock runs out, the game goes straight to game phase 8 (session over)
while the lap the player is on still counts once it is finished. Up to 0.7.5 that phase was the end of
the session at once: Bernie went quiet for that lap, its time and best lap were never said, and the
practice data run ended at the clock, without it (its fuel, energy and tyre wear). Now the session is over only once that lap is finished at the line (or the car is back in the
pits or the garage): the update that crosses the line still counts and calls the lap, the next one is
over. A race is not this, and is as it was: there the leader's flag ends the session."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_datarun as td  # noqa: E402

from race_engineer import datarun  # noqa: E402
from race_engineer import lmu_source as lmu  # noqa: E402
from race_engineer.engineer import Engineer  # noqa: E402
from race_engineer.radio import Radio  # noqa: E402

PRACTICE, QUALIFYING, WARMUP, RACE = 1, 5, 9, 10


class ClockLapTests(unittest.TestCase):
    """The rule itself (lmu_source.ClockLap), with no game."""

    def feed(self, cl, ended, laps, status=0, in_pit=False, live=True, et=0.0):
        return cl.update(ended=ended, laps=laps, finish_status=status, in_pit=in_pit, live=live, et=et)

    def test_the_lap_on_as_the_clock_runs_out_is_driven_to_the_line_then_the_session_is_over(self):
        cl = lmu.ClockLap()
        self.assertEqual(self.feed(cl, False, 6, et=100.0), (False, None))
        self.assertEqual(self.feed(cl, True, 6, et=101.0), (False, "lap"))      # the clock has run out
        self.assertEqual(self.feed(cl, True, 6, et=150.0), (False, "lap"))
        self.assertEqual(self.feed(cl, True, 7, et=160.0), (False, "done"))     # over the line: still counted
        self.assertEqual(self.feed(cl, True, 7, status=1, et=161.0), (True, "done"))   # the next update: over
        self.assertEqual(self.feed(cl, True, 8, status=1, et=300.0), (True, "done"))   # and it stays over

    def test_the_games_finish_at_the_line_is_the_crossing_too(self):
        cl = lmu.ClockLap()
        self.feed(cl, True, 6, et=101.0)
        self.assertEqual(self.feed(cl, True, 6, status=1, et=160.0), (False, "done"))
        self.assertEqual(self.feed(cl, True, 7, status=1, et=160.5), (True, "done"))
        # The clock running out on the very update the car crosses the line with the game saying finished.
        cl = lmu.ClockLap()
        self.feed(cl, False, 6, et=100.0)
        self.assertEqual(self.feed(cl, True, 7, status=1, et=100.2), (False, "done"))
        self.assertEqual(self.feed(cl, True, 7, status=1, et=100.4), (True, "done"))

    def test_in_the_pits_the_garage_at_the_monitor_or_out_the_session_is_over_at_once(self):
        for kw in ({"in_pit": True}, {"live": False}, {"status": 2}, {"status": 3}, {"status": 1}):
            with self.subTest(**kw):
                cl = lmu.ClockLap()
                self.feed(cl, False, 6, et=100.0)
                self.assertEqual(self.feed(cl, True, 6, et=101.0, **kw), (True, None))
        # Into the pit lane on that lap, or back to the garage: over then, never "done".
        for kw in ({"in_pit": True}, {"live": False}, {"status": 2}):
            with self.subTest(later=kw):
                cl = lmu.ClockLap()
                self.feed(cl, True, 6, et=101.0)
                self.assertEqual(self.feed(cl, True, 6, et=140.0, **kw), (True, None))
                self.assertEqual(self.feed(cl, True, 7, et=160.0), (True, None))

    def test_a_car_stopped_on_the_track_is_over_once_the_lap_has_taken_too_long(self):
        cl = lmu.ClockLap()
        self.feed(cl, True, 6, et=1000.0)
        self.assertEqual(self.feed(cl, True, 6, et=1000.0 + lmu.CLOCK_LAP_MAX_S - 1), (False, "lap"))
        self.assertEqual(self.feed(cl, True, 6, et=1000.0 + lmu.CLOCK_LAP_MAX_S + 1), (True, None))

    def test_a_new_session_starts_again(self):
        cl = lmu.ClockLap()
        self.feed(cl, True, 6, in_pit=True, et=101.0)
        cl.reset()
        self.assertEqual(self.feed(cl, False, 0, et=5.0), (False, None))
        self.assertEqual(self.feed(cl, True, 0, et=6.0), (False, "lap"))


LAP_S = (100.0, 100.0, 100.4, 99.2)     # laps 4 to 7: the first seen (not clean), two clean, the quickest
ET0 = 3000.0                              # lap 4 begins
CLOCK_AT = ET0 + sum(LAP_S[:3]) + 50.0    # the clock runs out half way round lap 7


@unittest.skipUnless(sys.platform == "win32", "the game and its shared memory are Windows only")
class LmuClockLapTests(unittest.TestCase):
    """Le Mans Ultimate's reader, the engineer and the radio together, on a stand-in for the game's
    shared memory (tests/test_lmu_source.py's FakeGame)."""

    def setUp(self):
        import test_lmu_source as tl
        self.tl = tl
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = tl.FakeGame(f"RaceEngineerClockLap_{os.getpid()}_{id(self)}")
        self.addCleanup(self.game.close)
        self.me, self.tele = self.game.add_car(7, b"Test Driver", b"McLaren Custom Team 2025 #397", b"GT3", 2, player=True)
        self.other, _ = self.game.add_car(3, b"A Rival", b"Ford Custom Team 2025 #12", b"GT3", 1)
        self.tele.mFuel, self.tele.mFuelCapacity, self.tele.mVirtualEnergy = 60.0, 100.0, 0.80
        self.tele.mFrontTireCompoundName = self.tele.mRearTireCompoundName = b"Medium"
        for w in self.tele.mWheel:
            w.mWear = 0.95
        info = self.game.data.scoring.scoringInfo
        info.mEndET = CLOCK_AT
        self.me.mCountLapFlag = self.other.mCountLapFlag = 2
        # web_api_port=None: tests must never talk to a real game on this PC.
        self.src = lmu.LmuSource(cache_dir=self.tmp.name, map_name=self.game.name, web_api_port=None)

    def drive(self, session, until_et, step=2.0, on_update=None, eng=None):
        """Drive laps 4 to 7 (LAP_S) from ET0, the game going to phase 8 as the clock runs out, until
        `until_et`. Every update: the snapshot, the engineer's state and the radio's calls made then."""
        info = self.game.data.scoring.scoringInfo
        info.mSession = session
        eng, radio, out = eng or Engineer(log_dir=None), Radio(), []
        starts = [ET0]
        for t in LAP_S:
            starts.append(starts[-1] + t)
        fuel = 60.0
        et = ET0 + 1.0
        while et <= until_et:
            lap = max(i for i, s in enumerate(starts) if s <= et)         # laps done since lap 3
            # After lap 7 the car drives on at the same pace (its burn goes on as on any lap).
            frac = min(0.999, (et - starts[lap]) / (LAP_S[lap] if lap < len(LAP_S) else LAP_S[-1]))
            laps = 3 + lap
            self.game.place_car(self.me, frac * self.tl.LENGTH, laps)
            self.game.place_car(self.other, ((frac + 0.5) % 1.0) * self.tl.LENGTH, laps)
            self.me.mLapStartET = starts[min(lap, len(LAP_S) - 1)]
            if lap > 0:
                self.me.mLastLapTime = LAP_S[lap - 1]
                self.me.mBestLapTime = min(LAP_S[1:lap]) if lap > 1 else LAP_S[0]
            self.tele.mFuel = fuel - 2.5 * (lap + frac)
            self.tele.mVirtualEnergy = 0.80 - 0.03 * (lap + frac)
            info.mGamePhase = 8 if et >= CLOCK_AT else 5
            self.game.publish(et)
            snap = self.src.poll()
            state = eng.update(snap)
            radio.calls = []
            radio.update(snap, state, eng.lap_log)
            out.append((et, snap, state, [str(c) for c in radio.calls]))
            if on_update:
                on_update(et, snap, state)
            et += step
        return eng, out

    def crossing(self, out):
        """The update that crossed the line to end lap 7, and the ones after it."""
        i = next(k for k, (_, s, _, _) in enumerate(out) if next(c for c in s.cars if c.id == 7).laps == 7)
        return out[i], out[i + 1:]

    def test_after_the_clock_the_lap_is_called_at_the_line_with_its_best_lap_then_quiet(self):
        for session in (PRACTICE, QUALIFYING, WARMUP):
            with self.subTest(session=session):
                eng, out = self.drive(session, ET0 + sum(LAP_S) + 30.0)
                during = [(s, st) for et, s, st, _ in out if CLOCK_AT <= et and s.extra["clock_lap"]]
                self.assertTrue(during)
                for s, st in during:                           # the clock has run out, the lap goes on
                    self.assertFalse(s.finished)
                    self.assertEqual(s.flag, "green")
                    self.assertFalse(st["session"]["finished"])
                    self.assertEqual(s.extra["game_phase"], 8)
                (_, s, st, words), after = self.crossing(out)
                self.assertFalse(s.finished)                   # the update over the line still counts it
                self.assertTrue(s.extra["clock_lap_done"])
                self.assertTrue(s.extra["player_finished"])
                self.assertIn("Lap 1:39.2, best lap.", words)  # its time and best lap, at the line
                logged = eng.lap_log[-1]
                self.assertEqual((logged["lap"], logged["lap_time_s"], logged["clean"]), (7, 99.2, True))
                # The lap's fuel and energy counted, as on every lap: 2.5 L and 3% a lap.
                self.assertAlmostEqual(logged["fuel_used_l"], 2.5, delta=0.1)
                self.assertAlmostEqual(logged["energy_used"], 3.0, delta=0.15)
                self.assertTrue(after)
                for _, s2, st2, words2 in after:               # then the session is over: quiet
                    self.assertTrue(s2.finished)
                    self.assertEqual(s2.flag, "finish")
                    self.assertTrue(st2["session"]["finished"])
                    self.assertEqual(words2, [])
                self.assertEqual([e["lap"] for e in eng.lap_log], [4, 5, 6, 7])

    def test_back_in_the_pits_after_the_clock_the_session_is_over_at_once(self):
        def into_pits(et, snap, state):
            if et >= CLOCK_AT + 20.0:
                self.me.mInPits = True
        eng, out = self.drive(PRACTICE, CLOCK_AT + 30.0, on_update=into_pits)
        over = [s.finished for et, s, _, _ in out if et >= CLOCK_AT]
        self.assertEqual(over[:5], [False] * 5)
        self.assertTrue(over[-1])
        self.assertFalse(out[-1][1].extra["player_finished"])
        self.assertFalse(out[-1][1].extra["clock_lap_done"])

    def test_a_race_is_as_it_was_the_flag_ends_it_at_once(self):
        eng, out = self.drive(RACE, ET0 + sum(LAP_S) + 10.0)
        for et, s, st, words in out:
            if et >= CLOCK_AT:
                self.assertTrue(s.finished)
                self.assertEqual(s.flag, "finish")
                self.assertFalse(s.extra["clock_lap"])
                self.assertFalse(s.extra["clock_lap_done"])
                self.assertFalse(any(w.startswith("Lap 1:39.2") for w in words))
            else:
                self.assertFalse(s.finished)

    def test_the_data_run_is_fed_the_last_lap_before_the_session_is_over(self):
        # What the engineer hands the practice data run (Engineer._run_feed): every update's update()
        # and every line's lap(), in order.
        seen = []

        class Recorder(datarun.DataRun):
            def update(self, **kw):
                seen.append(("update", kw["over"], kw["clock_out"], kw["at_line"], kw["laps"]))
                return super().update(**kw)

            def lap(self, **kw):
                seen.append(("lap", kw["lap"], kw["fuel_used_l"] is not None, kw["energy_used"] is not None))
                return super().lap(**kw)

        eng = Engineer(log_dir=None)

        def start(et, snap, state):
            if eng._run is None:
                eng._run = Recorder(game="lmu", track=snap.track_name, car=None, cls="GT3", kind="dry")
        self.drive(PRACTICE, ET0 + sum(LAP_S) + 6.0, on_update=start, eng=eng)
        i = seen.index(("lap", 7, True, True))
        self.assertEqual(seen[i - 1], ("update", False, True, True, 7))     # the line: not over, no time left
        self.assertEqual(seen[i + 1][:4], ("update", True, True, True))     # then over, the lap done at the line
        before = [x for x in seen[:i] if x[0] == "update" and x[2]]
        self.assertTrue(before)
        self.assertTrue(all(not x[1] for x in before))                     # never over while the lap is on


class DataRunClockLapTests(unittest.TestCase):
    """The practice data run's last lap after the clock (datarun.DataRun, fed as the engineer feeds it)."""

    def run_to_last_lap(self):
        """A whole run to the second stint's last lap but one."""
        car = td.ScriptCar(td.new_run(), tank=96.0, burn=2.55)
        for _ in range(150):
            p = car.run._plan
            if car.run.phase == "run2" and p is not None and car.laps + 1 >= p["end_lap"]:
                return car
            if car.in_pit:
                car.tick(1.0)
                car.set_car()
                car.leave()
            elif car.box_lap is not None and car.laps + 1 >= car.box_lap:
                car.box()
            else:
                car.lap()
        raise AssertionError("never reached the second stint's last lap")

    def clock_lap(self, car):
        """The last lap with the clock running out half way round it: no time left, not over; the
        line; then the session over with the lap done at the line."""
        t = car.lap_time()
        car.age += 1
        car.session_s = car.t + t / 2.0
        car.tick(t / 2.0, over=False, time_left_s=0.0, clock_out=True)
        car.use()
        car.tick(t / 2.0, over=False, time_left_s=0.0, clock_out=True)
        car.run.lap(lap=car.laps, lap_s=t, clean=True, fuel_l=car.fuel, fuel_used_l=car.burn,
                    energy_used=car.eburn, tyre_age=car.age, wear=1.9)
        car.collect()
        car.tick(0.5, over=True, time_left_s=0.0, clock_out=True, at_line=True)

    def test_the_last_lap_after_the_clock_is_counted_and_the_run_is_complete_after_it(self):
        car = self.run_to_last_lap()
        done = car.run._done
        clean = (len(car.run._fuel_used), len(car.run._energy_used), len(car.run._wear))
        self.clock_lap(car)
        self.assertEqual(car.run._done, done + 1)                        # the last lap counted ...
        self.assertEqual((len(car.run._fuel_used), len(car.run._energy_used), len(car.run._wear)),
                         tuple(n + 1 for n in clean))                    # ... its fuel, energy and wear too
        self.assertEqual(car.run.phase, "done")
        self.assertTrue(car.run.complete)
        self.assertTrue(car.run.session_done)
        self.assertEqual(car.words[-1][0], "datarun_done")
        self.assertTrue(car.words[-1][1].startswith("Data run complete."))
        self.assertIn("60 minute session done.", car.words[-1][1])

    def test_a_second_stint_one_lap_short_of_its_plan_at_the_clocks_end_is_the_end_of_the_plan(self):
        car = self.run_to_last_lap()
        car.run._plan["end_lap"] += 1          # the plan had one lap more than the clock gave
        self.clock_lap(car)
        self.assertEqual(car.run.phase, "done")
        self.assertTrue(car.run.complete)
        self.assertTrue(car.run.session_done)
        self.assertTrue(car.words[-1][1].startswith("Data run complete."))
        # Two laps short: cut short by the session's end, as ever (not its session).
        car = self.run_to_last_lap()
        car.run._plan["end_lap"] += 2
        self.clock_lap(car)
        self.assertEqual(car.run.phase, "done")
        self.assertFalse(car.run.session_done)

    def test_the_session_over_mid_lap_as_ever_is_cut_short(self):
        # A source that ends the session as the clock runs out (no lap after it): not the plan's end.
        car = self.run_to_last_lap()
        car.tick(30.0, over=True, time_left_s=0.0)
        self.assertEqual(car.run.phase, "done")
        self.assertFalse(car.run.session_done)

    def test_with_the_clock_run_out_the_run_never_plans_on_an_hour(self):
        # No time left is no laps (never "no clock", which a session is planned on as an hour).
        run = td.new_run()
        run.update(laps=3, in_pit=False, time_left_s=0.0, clock_out=True, lap_s=120.0)
        self.assertEqual(run._time_left(), 1.0)
        run.update(laps=3, in_pit=False, time_left_s=0.0, lap_s=120.0)
        self.assertIsNone(run._time_left())
        self.assertIsNone(datarun.run_plan(time_left_s=1.0, lap_s=120.0))


if __name__ == "__main__":
    unittest.main()
