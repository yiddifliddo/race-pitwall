"""Local yellows ahead (yellows.py): the state, the once-a-lap rule, the call, the Engineer and the readers.

No game, no server, no sound: the watch is fed made-up states, PitCalls made-up states, the Engineer
made-up snapshots, the simulator its own race, and the Le Mans Ultimate reader the test stand-in for
its shared memory.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import yellows
from race_engineer.engineer import Engineer
from race_engineer.model import CarSnap, Snapshot
from race_engineer.pitcalls import PitCalls, next_stop
from race_engineer.simulator import Simulator
from race_engineer.voice import LIVE_STALE_S
from race_engineer.yellows import ALL_WORDS, REPEAT_S, SLOW_KPH, YellowWatch, words, yellow_state

ROOT = Path(__file__).resolve().parent.parent
CUR = {1: None, 2: (30.0,), 3: (30.0, 31.0)}       # cur_sectors as the game gives them, by the sector the car is in


def ys(lit=(), sector=1, laps=3, in_pit=False, speed=200.0, local_only=True, live=True, racing=True):
    """state["yellow_ahead"] as the engineer gives it; `lit`: the sectors lit, 1-based."""
    flags = [i + 1 in lit for i in range(3)]
    return yellow_state(flags, CUR[sector], laps, in_pit, speed, local_only=local_only, live=live, racing=racing)


class Driver:
    """Drives the watch: each step is one update, `dt` seconds after the last."""

    def __init__(self, t=100.0):
        self.w, self.t, self.said = YellowWatch(), t, []

    def step(self, dt=1.0, **kw):
        self.t += dt
        got = self.w.update(self.t, ys(**kw))
        if got:
            self.said.append(got)
        return got

    def run(self, seconds, dt=1.0, **kw):
        out = []
        for _ in range(round(seconds / dt)):
            got = self.step(dt, **kw)
            if got:
                out.append(got)
        return out

    def lap(self, lit, laps, sector_s=30.0):
        """One whole lap, sector by sector, with the sectors `lit` lit all the way round."""
        out = []
        for sector in (1, 2, 3):
            out += self.run(sector_s, lit=lit, sector=sector, laps=laps)
        return out


class WordsTests(unittest.TestCase):
    def test_the_words(self):
        self.assertEqual(words([2]), "Yellow in sector two.")
        self.assertEqual(words([1]), "Yellow in sector one.")
        self.assertEqual(words([2, 3]), "Yellow in sectors two and three.")
        self.assertEqual(words([3, 1]), "Yellow in sectors three and one.")
        self.assertEqual(ALL_WORDS, "Yellow in all three sectors.")
        for w in (words([1]), words([2, 3]), ALL_WORDS):
            self.assertNotIn("course", w.lower())                # never a full-course yellow: LMU has none
            self.assertNotIn("box", w.lower())                   # never a reason to pit


class StateTests(unittest.TestCase):
    def test_the_sector_the_car_is_in_and_what_is_ahead(self):
        self.assertIsNone(yellow_state(None, None, 3, False, 200.0, local_only=True, live=True, racing=True))
        self.assertIsNone(yellow_state([], None, 3, False, 200.0, local_only=True, live=True, racing=True))
        s = ys(lit=(2,), sector=1)
        self.assertEqual(s, {"sector": 1, "lit": [2], "ahead": [2], "lap": 3, "slow": False, "watch": True})
        self.assertEqual(ys(lit=(1, 3), sector=1)["ahead"], [1])            # sector 3 is behind
        self.assertEqual(ys(lit=(1, 3), sector=3)["ahead"], [3, 1])         # sector 3's next is sector 1
        self.assertEqual(ys(lit=(1,), sector=2)["ahead"], [])
        self.assertEqual(ys(lit=(1, 2, 3), sector=2)["lit"], [1, 2, 3])
        # A third time in cur_sectors (never given, but): still sector 3.
        self.assertEqual(yellow_state([False] * 3, (1.0, 2.0, 3.0), 3, False, 200.0, local_only=True, live=True,
                                      racing=True)["sector"], 3)

    def test_the_games_own_sector_number_comes_first(self):
        # Le Mans Ultimate's mSector (extra["player_sector"]) over the lap's sector times: with no sector
        # time yet (an out-lap, a lap the game does not time) the car in sector 3 still looks ahead to 1.
        def state(game_sector, cur=None, lit=(1,)):
            return yellow_state([i + 1 in lit for i in range(3)], cur, 3, False, 200.0, local_only=True,
                                live=True, racing=True, game_sector=game_sector)
        self.assertEqual((state(3)["sector"], state(3)["ahead"]), (3, [1]))
        self.assertEqual(state(2, cur=(30.0, 31.0))["sector"], 2)
        for odd in (None, 0, 4, True, "2"):                                 # nothing usable: the sector times
            self.assertEqual(state(odd, cur=(30.0,))["sector"], 2, odd)

    def test_when_calls_may_be_made(self):
        self.assertFalse(ys(in_pit=True)["watch"])
        self.assertFalse(ys(live=False)["watch"])
        self.assertFalse(ys(racing=False)["watch"])
        self.assertFalse(ys(local_only=False)["watch"])                     # iRacing: cautions, a pace car
        self.assertTrue(ys(speed=SLOW_KPH - 1)["slow"])
        self.assertFalse(ys(speed=SLOW_KPH - 1, in_pit=True)["slow"])       # the pit lane is not a stop on track
        self.assertFalse(ys(speed=None)["slow"])
        self.assertFalse(ys(speed=True)["slow"])


class WatchTests(unittest.TestCase):
    def test_a_yellow_in_the_sector_the_car_is_in_is_said_once(self):
        d = Driver()
        self.assertEqual(d.run(10, sector=2), [])
        self.assertEqual(d.step(lit=(2,), sector=2), "Yellow in sector two.")
        self.assertEqual(d.run(20, lit=(2,), sector=2), [])                 # once
        self.assertEqual(d.run(30, lit=(2,), sector=3), [])                 # behind now

    def test_the_next_sector_is_said_and_one_behind_is_not(self):
        d = Driver()
        self.assertEqual(d.run(10, lit=(1,), sector=2), [])                 # sector 1 is behind
        self.assertEqual(d.step(lit=(1,), sector=3), "Yellow in sector one.")   # now it is next
        self.assertEqual(d.run(20, lit=(1,), sector=3), [])
        # Over the line into sector 1 (the lap count moves on): the same approach, not said again.
        self.assertEqual(d.run(20, lit=(1,), sector=1, laps=4), [])

    def test_at_most_once_a_lap_and_again_next_lap_if_still_lit(self):
        d = Driver()
        self.assertEqual(d.lap((3,), laps=3), ["Yellow in sector three."])   # said as sector 2 begins
        self.assertEqual(d.lap((3,), laps=4), ["Yellow in sector three."])   # the next lap, still lit
        self.assertEqual(d.lap((), laps=5), [])                              # cleared: nothing ("Clear" not needed)

    def test_off_and_on_again_in_the_same_approach_is_not_said_twice(self):
        d = Driver()
        self.assertEqual(d.step(lit=(2,), sector=2), "Yellow in sector two.")
        d.run(5, sector=2)
        self.assertEqual(d.run(10, lit=(2,), sector=2), [])

    def test_two_sectors_ahead_at_once_are_one_call(self):
        d = Driver()
        self.assertEqual(d.step(lit=(2, 3), sector=2), "Yellow in sectors two and three.")
        self.assertEqual(d.run(30, lit=(2, 3), sector=3), [])               # three was said with two
        # One ahead already said, the other newly lit: only the new one.
        d = Driver()
        self.assertEqual(d.step(lit=(2,), sector=2), "Yellow in sector two.")
        self.assertEqual(d.step(lit=(2, 3), sector=2), "Yellow in sector three.")

    def test_all_three_lit_is_one_call_a_lap(self):
        d = Driver()
        self.assertEqual(d.step(lit=(1, 2, 3), sector=2), ALL_WORDS)
        self.assertEqual(d.run(29, lit=(1, 2, 3), sector=2), [])
        self.assertEqual(d.run(30, lit=(1, 2, 3), sector=3), [])            # nothing sector by sector
        self.assertEqual(d.run(30, lit=(1, 2, 3), sector=1, laps=4), [])
        self.assertEqual(d.step(lit=(1, 2, 3), sector=2, laps=4), ALL_WORDS)   # a lap on, still lit
        # Down to one lit in the lap it was said: that sector was in "all three".
        self.assertEqual(d.run(10, lit=(3,), sector=2, laps=4), [])

    def test_never_in_the_pit_lane_and_said_after_the_exit(self):
        d = Driver()
        self.assertEqual(d.run(20, lit=(1,), sector=1, in_pit=True), [])
        self.assertEqual(d.step(lit=(1,), sector=1), "Yellow in sector one.")

    def test_never_when_not_live_not_racing_or_not_local_only(self):
        for kw in ({"live": False}, {"racing": False}, {"local_only": False}):
            d = Driver()
            self.assertEqual(d.run(20, lit=(2,), sector=2, **kw), [], kw)
        d = Driver()                                                           # back in the car: said then
        d.run(20, lit=(2,), sector=2, live=False)
        self.assertEqual(d.step(lit=(2,), sector=2), "Yellow in sector two.")

    def test_the_players_own_stop_is_not_said(self):
        d = Driver()
        self.assertEqual(d.run(10, lit=(2,), sector=2, speed=5.0), [])     # spun: its own yellow
        self.assertEqual(d.run(20, lit=(2,), sector=2, speed=120.0), [])   # going again: not said this lap
        self.assertEqual(d.run(30, lit=(2,), sector=3), [])
        self.assertEqual(d.step(lit=(2,), sector=1, laps=4), "Yellow in sector two.")   # a lap on: said
        # Nearly stopped with the next sector lit, its own not: the next one is said once going again.
        d = Driver()
        self.assertEqual(d.run(5, lit=(3,), sector=2, speed=5.0), [])
        self.assertEqual(d.step(lit=(3,), sector=2), "Yellow in sector three.")

    def test_the_players_own_stop_lit_a_moment_late_is_not_said(self):
        # Spun in sector 2 with nothing lit; the game lights sector 2 a few seconds after the car is going
        # again: its own stop, not said on this lap (said a lap on if still lit).
        d = Driver()
        self.assertEqual(d.run(4, sector=2, speed=5.0), [])
        self.assertEqual(d.run(3, sector=2), [])
        self.assertEqual(d.run(10, lit=(2,), sector=2), [])
        self.assertEqual(d.run(30, lit=(2,), sector=3), [])
        self.assertEqual(d.step(lit=(2,), sector=1, laps=4), "Yellow in sector two.")
        # Lit well after the car got going (past OWN_S): another car's, said.
        d = Driver()
        d.run(4, sector=2, speed=5.0)
        self.assertEqual(d.run(yellows.OWN_S + 1, sector=2), [])
        self.assertEqual(d.step(lit=(2,), sector=2), "Yellow in sector two.")
        # Another sector lit just after the stop is not the car's own: said.
        d = Driver()
        d.run(4, sector=2, speed=5.0)
        self.assertEqual(d.step(lit=(3,), sector=2), "Yellow in sector three.")
        # A stop in the first seconds of the race (no calls due yet) is still the car's own.
        d = Driver()
        d.run(4, sector=2, speed=5.0, racing=False)
        self.assertEqual(d.run(3, lit=(2,), sector=2), [])

    def test_never_twice_within_the_repeat_time(self):
        # A lap count that moves on a moment before the sector times clear: sector 3 with laps 4 for an
        # update, then sector 1 of lap 4. Sector 1 is not said twice.
        d = Driver()
        self.assertEqual(d.step(lit=(1,), sector=3, laps=3), "Yellow in sector one.")
        self.assertEqual(d.step(lit=(1,), sector=3, laps=4), None)
        self.assertEqual(d.step(lit=(1,), sector=1, laps=4), None)
        d.run(REPEAT_S, lit=(1,), sector=1, laps=4)
        self.assertEqual(d.said, ["Yellow in sector one."])

    def test_a_clock_gone_back_is_a_new_session(self):
        d = Driver()
        self.assertEqual(d.step(lit=(2,), sector=2), "Yellow in sector two.")
        d.t = 5.0
        self.assertEqual(d.step(lit=(2,), sector=2, laps=0), "Yellow in sector two.")

    def test_nothing_without_flags(self):
        self.assertIsNone(YellowWatch().update(100.0, None))


def make_state(t, lit=(), sector=2, lap=7, in_pit=False, finished=False, next_lap=20, speed=200.0):
    plan = {"id": "A", "key": "long", "name": "Run long", "stop_count": 1, "tyre_risk": False,
            "stops": [{"lap": next_lap, "add_l": 40.0, "energy_to_pct": None, "new_tyres": False, "est_stop_s": 60}]}
    state = {"session": {"elapsed_s": t, "finished": finished, "race": True},
             "player": {"id": 1, "lap": lap, "in_pit": in_pit}, "cars": [{"id": 1, "frac": 0.5}],
             "plans": [plan], "call": {"recommended": "A"}, "guide": None,
             "tyres": {"laps_left": None, "worst_wheel": None, "sets_used": 1, "failed": [], "punctured": []},
             "limiter": None, "yellow_ahead": ys(lit=lit, sector=sector, laps=lap - 1, in_pit=in_pit, speed=speed)}
    state["next_stop"] = next_stop(state)
    return state


class CallTests(unittest.TestCase):
    def test_an_urgent_live_call_said_once(self):
        calls = PitCalls()
        self.assertEqual(calls.update(make_state(100.0)), [])
        said = calls.update(make_state(101.0, lit=(2,)))
        self.assertEqual(said, ["Yellow in sector two."])
        self.assertTrue(said[0].urgent)
        self.assertEqual(said[0].stale_s, LIVE_STALE_S)
        self.assertEqual(said[0].figures, {"lap": 7, "sector": 2, "lit": [2], "ahead": [2]})
        self.assertIsNotNone(said[0].cid)
        self.assertEqual(calls.update(make_state(102.0, lit=(2,))), [])

    def test_it_goes_ahead_of_an_info_call(self):
        calls, seen = PitCalls(), []
        real = calls._update

        def spy(state, voice_free, speaker_free):
            seen.append((voice_free, speaker_free))
            return real(state, voice_free, speaker_free)

        calls._update = spy
        calls.update(make_state(100.0), voice_free=True, speaker_free=True)
        said = calls.update(make_state(101.0, lit=(3,)), voice_free=True, speaker_free=True)
        self.assertEqual(said[0], "Yellow in sector three.")
        self.assertEqual(seen, [(True, True), (False, False)])

    def test_never_a_reason_to_pit(self):
        # A box call due this lap is the same box call with a yellow ahead or not; with no stop due, a
        # yellow brings none.
        plain, yellow = PitCalls(), PitCalls()
        a = [str(c) for c in plain.update(make_state(100.0, lap=20, sector=3))]
        b = [str(c) for c in yellow.update(make_state(100.0, lit=(3,), lap=20, sector=3))]
        self.assertEqual(b, ["Yellow in sector three."] + a)
        calls = PitCalls()
        said = calls.update(make_state(100.0, lit=(2, 3), lap=7, next_lap=30))
        self.assertEqual(said, ["Yellow in sectors two and three."])

    def test_nothing_after_the_flag_or_in_the_pit_lane(self):
        calls = PitCalls()
        self.assertEqual(calls.update(make_state(100.0, lit=(2,), finished=True)), [])
        self.assertEqual(calls.update(make_state(101.0, lit=(2,), in_pit=True)), [])
        self.assertEqual(calls.update(make_state(102.0, lit=(2,))), ["Yellow in sector two."])

    def test_no_state_no_call(self):
        st = make_state(100.0, lit=(2,))
        st["yellow_ahead"] = None
        self.assertEqual(PitCalls().update(st), [])
        del st["yellow_ahead"]
        self.assertEqual(PitCalls().update(st), [])


def snap(t, lit=(), sector=2, extra=None, speed=200.0, in_pit=False):
    me = CarSnap(id=1, number="7", driver="Test Driver", cls="LMGT3", place=1, laps=3,
                 lap_frac=(0.15, 0.5, 0.85)[sector - 1], x=0.0, y=0.0, speed_kph=speed, in_pit=in_pit,
                 last_lap_s=100.0, best_lap_s=100.0, cur_sectors=CUR[sector])
    ex = {"game": "lmu", "full_course_yellow": None}
    ex.update(extra or {})
    return Snapshot(elapsed_s=t, time_left_s=3000.0, flag="green", yellow_sectors=[i + 1 in lit for i in range(3)],
                    cars=[me], player_id=1, fuel_l=50.0, fuel_capacity_l=100.0, energy_pct=None, track_name="Test Ring",
                    track_length_m=5000.0, finished=False, tyre_tread_pct=[90.0] * 4, tyre_compound="Medium", extra=ex)


class EngineerTests(unittest.TestCase):
    def test_the_engineer_gives_it_and_the_call_follows(self):
        eng, calls = Engineer(log_dir=None), PitCalls()
        st = eng.update(snap(100.0))
        self.assertEqual(st["yellow_ahead"], {"sector": 2, "lit": [], "ahead": [], "lap": 3, "slow": False,
                                              "watch": True})
        self.assertEqual([c for c in calls.update(st) if "Yellow" in c], [])
        st = eng.update(snap(101.0, lit=(3,)))
        self.assertEqual((st["yellow_ahead"]["ahead"], st["yellow_ahead"]["watch"]), ([3], True))
        self.assertIn("Yellow in sector three.", calls.update(st))

    def test_the_plan_and_the_call_are_the_same_with_a_yellow_ahead(self):
        a, b = Engineer(log_dir=None), Engineer(log_dir=None)
        sa, sb = a.update(snap(100.0)), b.update(snap(100.0, lit=(2, 3)))
        for key in ("call", "next_stop", "plans", "guide", "pit_window"):
            self.assertEqual(sa.get(key), sb.get(key), key)

    def test_watch_off_where_a_yellow_is_not_local_only_or_the_car_is_not_driven(self):
        cases = [({"game": "iracing", "full_course_yellow": False}, {}),      # iRacing: cautions, a pace car
                 ({"no_racing": True}, {}),                                  # the formation, the first seconds
                 ({"in_realtime": False}, {}),                               # at the monitor
                 ({"player_control": "ai"}, {}),                             # the AI driving
                 ({}, {"in_pit": True})]
        for extra, kw in cases:
            st = Engineer(log_dir=None).update(snap(100.0, lit=(2,), extra=extra, **kw))
            self.assertFalse(st["yellow_ahead"]["watch"], (extra, kw))
            self.assertEqual([c for c in PitCalls().update(st) if "Yellow" in c], [], (extra, kw))


class SimulatorTests(unittest.TestCase):
    def test_the_simulators_stopped_cars_are_called_ahead_at_most_once_a_lap(self):
        sim = Simulator(race_minutes=30, seed=3)
        eng, calls, made = Engineer(log_dir=None), PitCalls(), []
        while not sim.finished:
            sim.step(0.5)
            state = eng.update(sim.snapshot())
            for c in calls.update(state):
                if c.startswith("Yellow"):
                    y = state["yellow_ahead"]
                    made.append((y["lap"], y["sector"], str(c)))
                    self.assertTrue(y["watch"])
                    self.assertFalse(state["player"]["in_pit"])
                    self.assertTrue(y["ahead"] or len(y["lit"]) == 3)
            sim.follow(eng.orders)
        self.assertTrue(made, "the simulator's race should have a yellow ahead at some point")
        seen = set()
        for lap, sector, w in made:
            for name, n in (("one", 1), ("two", 2), ("three", 3)):
                if name in w and w != ALL_WORDS:
                    target = lap if n >= sector else lap + 1
                    self.assertNotIn((target, n), seen, made)
                    seen.add((target, n))


@unittest.skipUnless(sys.platform == "win32", "the game and its shared memory are Windows only")
class LmuTests(unittest.TestCase):
    def setUp(self):
        import test_lmu_source as t
        from race_engineer import lmu_source as lmu
        self.lmu = lmu
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = t.FakeGame(f"RaceEngineerTest_LmuYellows_{os.getpid()}_{id(self)}")
        self.addCleanup(self.game.close)
        self.me, self.tele = self.game.add_car(7, b"Test Driver", b"Test Car #7", b"GT3", 1, player=True)
        self.tele.mFuel, self.tele.mFuelCapacity = 60.0, 100.0
        self.game.place_car(self.me, 2400.0, 3, speed=60.0)                # 40% round: sector 2
        self.me.mCurSector1 = 30.0
        self.src = lmu.LmuSource(cache_dir=self.tmp.name, map_name=self.game.name, web_api_port=None)

    def test_a_sector_flag_from_the_game_is_called(self):
        info = self.game.data.scoring.scoringInfo
        eng, calls, said = Engineer(log_dir=None), PitCalls(), []
        for et in (500.0, 520.0):                                          # past the first seconds of the race
            self.game.publish(et)
            said += [c for c in calls.update(eng.update(self.src.poll())) if "Yellow" in c]
        self.assertEqual(said, [])
        info.mSectorFlag[self.lmu.SECTOR_FLAG_INDEX[2]] = self.lmu.SECTOR_FLAG_YELLOW   # sector 3: next
        self.game.publish(521.0)
        st = eng.update(self.src.poll())
        self.assertEqual((st["yellow_ahead"]["sector"], st["yellow_ahead"]["ahead"]), (2, [3]))
        self.assertIn("Yellow in sector three.", calls.update(st))
        self.assertIsNone(st["session"]["full_course_yellow"])

    def test_the_sector_the_car_is_in_is_the_games_own_number(self):
        # mSector 1, 2, 0 is sectors 1, 2, 3 (extra["player_sector"]), whatever the lap's sector times say:
        # here none yet (as on a lap the game does not time), with the car in sector 3.
        info = self.game.data.scoring.scoringInfo
        eng, calls = Engineer(log_dir=None), PitCalls()
        for et, sector, want in ((500.0, 1, 1), (510.0, 2, 2), (520.0, 0, 3)):
            self.me.mSector, self.me.mCurSector1 = sector, -1.0
            self.game.publish(et)
            snap_ = self.src.poll()
            self.assertEqual(snap_.extra["player_sector"], want, sector)
            self.assertEqual(eng.update(snap_)["yellow_ahead"]["sector"], want, sector)
        info.mSectorFlag[self.lmu.SECTOR_FLAG_INDEX[0]] = self.lmu.SECTOR_FLAG_YELLOW   # sector 1: next from 3
        self.game.publish(521.0)
        st = eng.update(self.src.poll())
        self.assertEqual((st["yellow_ahead"]["sector"], st["yellow_ahead"]["ahead"]), (3, [1]))
        self.assertIn("Yellow in sector one.", calls.update(st))
        self.me.mSector = 7                                                # never given: the sector times
        self.game.publish(522.0)
        self.assertIsNone(self.src.poll().extra["player_sector"])


class SourceTextTests(unittest.TestCase):
    def test_crewchief_is_credited(self):
        doc = (ROOT / "docs" / "LE-MANS-ULTIMATE.md").read_text(encoding="utf-8")
        part = next(line for line in doc.splitlines() if "Yellow in sector two." in line)
        self.assertIn("CrewChief", part)

    def test_read_only_and_no_full_course_yellow_words(self):
        text = (ROOT / "race_engineer" / "yellows.py").read_text(encoding="utf-8")
        for bad in ("urlopen", "requests", "mmap", "write("):
            self.assertNotIn(bad, text)
        self.assertEqual(yellows.SECTOR_WORDS, ("one", "two", "three"))


if __name__ == "__main__":
    unittest.main()
