"""The two spoken calls that are not about the stop: the gaps to the cars either side once a
lap, and a new best sector time. Nothing here makes a sound: the words are checked as strings."""
from __future__ import annotations

import contextlib
import io
import re
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer.engineer import Engineer
from race_engineer.pitcalls import PitCalls, gap_words, next_stop, sector_words
from race_engineer.sectors import SectorBests
from race_engineer.server import App
from race_engineer.simulator import Simulator
from test_pitcalls import QuietSpeaker, _EndLoop

INFO = ("Gap ", "Fastest sector")
SPOKEN = re.compile(r"^[A-Za-z0-9.,:%+' -]+$")      # what Speaker lets through unchanged


def rival(gap, **kw):
    return dict({"number": "8", "driver": "Test Driver", "gap_s": gap, "laps_apart": 0,
                 "closing_s_per_lap": None, "pit_stops": 0, "in_pit": False}, **kw)


class GapWordsTests(unittest.TestCase):
    def test_both_sides(self):
        words = gap_words({"ahead": rival(2.4), "behind": rival(1.8)})
        self.assertEqual(words, "Gap ahead 2.4 seconds. Gap behind 1.8 seconds.")
        self.assertRegex(words, SPOKEN)

    def test_only_more_than_a_second_and_each_side_on_its_own(self):
        self.assertEqual(gap_words({"ahead": rival(1.0), "behind": rival(3.0)}), "Gap behind 3.0 seconds.")
        self.assertEqual(gap_words({"ahead": rival(5.25), "behind": rival(0.4)}), "Gap ahead 5.3 seconds.")
        self.assertEqual(gap_words({"ahead": rival(1.0), "behind": rival(0.9)}), "")
        # Rounded half up to a tenth first: 1.04 is 1.0 (not said), 1.05 is 1.1 (said).
        self.assertEqual(gap_words({"ahead": rival(1.04)}), "")
        self.assertEqual(gap_words({"ahead": rival(1.05)}), "Gap ahead 1.1 seconds.")
        self.assertEqual(gap_words({"behind": rival(1.15)}), "Gap behind 1.2 seconds.")

    def test_leader_last_unknown_lapped_and_in_the_pits(self):
        self.assertEqual(gap_words({"ahead": None, "behind": rival(2.0)}), "Gap behind 2.0 seconds.")  # class leader
        self.assertEqual(gap_words({"ahead": rival(2.0), "behind": None}), "Gap ahead 2.0 seconds.")   # last in class
        self.assertEqual(gap_words({"ahead": rival(None), "behind": rival(2.0)}), "Gap behind 2.0 seconds.")
        self.assertEqual(gap_words({"ahead": rival(130.0, laps_apart=1), "behind": rival(2.0)}),
                         "Gap behind 2.0 seconds.")
        self.assertEqual(gap_words({"ahead": rival(4.0, in_pit=True), "behind": rival(2.0)}), "Gap behind 2.0 seconds.")
        self.assertEqual(gap_words(None), "")
        self.assertEqual(gap_words({"ahead": None, "behind": None}), "")


class SectorWordsTests(unittest.TestCase):
    def test_wording(self):
        self.assertEqual(sector_words(2, 31.42), "Fastest sector 2, 31.42.")
        self.assertEqual(sector_words(1, 31.415), "Fastest sector 1, 31.42.")      # halves up
        self.assertEqual(sector_words(3, 9.5), "Fastest sector 3, 9.50.")
        self.assertEqual(sector_words(3, 62.35), "Fastest sector 3, 1 minute 2.35.")
        self.assertEqual(sector_words(3, 59.996), "Fastest sector 3, 1 minute 0.00.")
        self.assertEqual(sector_words(2, 125.5), "Fastest sector 2, 2 minutes 5.50.")
        for words in (sector_words(3, 62.35), sector_words(2, 31.42)):
            self.assertRegex(words, SPOKEN)


def race_state(t, lap=5, rivals=None, in_pit=False, until=None, phase="run", failed=None, race=True,
               finished=False, sector=None, laps_done=None):
    """A state as the Engineer makes it, cut down to what PitCalls reads."""
    stop = {"phase": phase, "laps_until": until, "take": {"add_l": 40.0, "new_tyres": None}, "warning": None}
    if phase == "box" and until is None:
        stop["warning"] = "Not enough fuel to complete another lap."
    return {
        "session": {"elapsed_s": t, "finished": finished, "race": race},
        "player": {"id": 1, "lap": lap, "laps_done": lap - 1 if laps_done is None else laps_done,
                   "in_pit": in_pit},
        "cars": [{"id": 1, "frac": 0.02, "cls": "GT3"}],
        "next_stop": stop, "tyres": {"failed": failed or []},
        "rivals": {"ahead": rival(2.4), "behind": rival(1.8)} if rivals is None else rivals,
        "fastest_sector": sector,
    }


class GapCallTests(unittest.TestCase):
    def lap(self, calls, lap, t0, seconds=15.0, **kw):
        """Cross the line onto `lap` at t0 and drive `seconds` of it, 2 updates a second."""
        said = []
        for i in range(int(seconds * 2)):
            said += calls.update(race_state(t0 + i * 0.5, lap=lap, **kw))
        return said

    def test_once_a_lap_a_few_seconds_after_the_line(self):
        calls = PitCalls()
        self.lap(calls, 4, 0.0, seconds=60.0)            # the line not seen before: nothing on this lap
        said, when = [], []
        for i in range(30):
            out = calls.update(race_state(100.0 + i * 0.5, lap=5))
            said += out
            when += [100.0 + i * 0.5] * len(out)
        self.assertEqual(said, ["Gap ahead 2.4 seconds. Gap behind 1.8 seconds."])
        self.assertEqual(when, [102.5])                  # settled for 2.5 s after the line
        self.assertEqual(self.lap(calls, 5, 115.0, seconds=80.0), [])                 # once a lap
        self.assertEqual(self.lap(calls, 6, 200.0), ["Gap ahead 2.4 seconds. Gap behind 1.8 seconds."])

    def test_never_on_the_opening_lap(self):
        calls = PitCalls()
        self.assertEqual(self.lap(calls, 1, 0.0, seconds=30.0), [])
        calls = PitCalls()
        calls.update(race_state(0.0, lap=1, laps_done=0))
        # Over a line with no lap completed yet (a formation lap a game counts): not yet.
        self.assertEqual(self.lap(calls, 2, 100.0, laps_done=0), [])
        self.assertEqual(self.lap(calls, 3, 200.0), ["Gap ahead 2.4 seconds. Gap behind 1.8 seconds."])

    def test_only_in_a_race(self):
        calls = PitCalls()
        calls.update(race_state(0.0, lap=4, race=False))
        self.assertEqual(self.lap(calls, 5, 100.0, race=False), [])

    def test_nothing_when_both_gaps_are_a_second_or_less(self):
        calls = PitCalls()
        calls.update(race_state(0.0, lap=4))
        close = {"ahead": rival(1.0), "behind": rival(0.6)}
        self.assertEqual(self.lap(calls, 5, 100.0, rivals=close), [])

    def test_a_gap_that_flickers_at_the_line_is_not_said(self):
        calls, said = PitCalls(), []
        calls.update(race_state(0.0, lap=4))
        for i in range(30):                              # over and under a second every half second
            gap = 1.4 if i % 2 else 0.8
            said += calls.update(race_state(100.0 + i * 0.5, lap=5, rivals={"ahead": rival(gap), "behind": None}))
        self.assertEqual(said, [])

    def test_too_late_in_the_lap_is_not_said(self):
        calls = PitCalls()
        calls.update(race_state(0.0, lap=4))
        calls.update(race_state(100.0, lap=5, rivals={"ahead": None, "behind": None}))
        self.assertEqual(self.lap(calls, 5, 146.0, seconds=5.0), [])              # past the window

    def test_not_on_a_lap_with_a_stop_due(self):
        for kw in ({"until": 1}, {"until": 0, "phase": "box"}, {"phase": "box", "until": None},
                   {"failed": ["FL"]}):
            calls = PitCalls()
            calls.update(race_state(0.0, lap=4, **kw))
            said = self.lap(calls, 5, 100.0, **kw)
            self.assertFalse([w for w in said if w.startswith("Gap")], kw)
            self.assertTrue(said, kw)                   # the pit call itself is said
        calls = PitCalls()                               # two laps before the stop: said
        calls.update(race_state(0.0, lap=4, until=2))
        self.assertEqual(self.lap(calls, 5, 100.0, until=2), ["Gap ahead 2.4 seconds. Gap behind 1.8 seconds."])

    def test_box_in_3_laps_goes_first_on_the_same_lap(self):
        calls = PitCalls()
        calls.update(race_state(0.0, lap=4, until=4))
        self.assertEqual(self.lap(calls, 5, 100.0, until=3),
                         ["Box in 3 laps. Fuel, 40 litres.", "Gap ahead 2.4 seconds. Gap behind 1.8 seconds."])

    def test_not_on_the_out_lap_nor_in_the_pits(self):
        calls = PitCalls()
        calls.update(race_state(0.0, lap=4))
        self.assertEqual(self.lap(calls, 5, 100.0, seconds=3.0, in_pit=True), [])  # over the line in the pit lane
        self.assertEqual(self.lap(calls, 5, 103.0), [])                           # out of it: the out-lap
        self.assertEqual(self.lap(calls, 6, 200.0), ["Gap ahead 2.4 seconds. Gap behind 1.8 seconds."])

    def test_not_after_the_finish_and_not_when_switched_off(self):
        calls = PitCalls()
        calls.update(race_state(0.0, lap=4))
        self.assertEqual(self.lap(calls, 5, 100.0, finished=True), [])
        calls = PitCalls(gap_calls=False)
        calls.update(race_state(0.0, lap=4))
        self.assertEqual(self.lap(calls, 5, 100.0), [])


class SectorCallTests(unittest.TestCase):
    NEW = {"sector": 2, "time_s": 31.42, "lap": 5, "at_s": 100.0, "previous_s": 31.6}

    def test_said_at_once_and_once_only(self):
        calls = PitCalls()
        calls.update(race_state(90.0, lap=5))
        self.assertEqual(calls.update(race_state(100.0, lap=5, sector=self.NEW)), ["Fastest sector 2, 31.42."])
        said = []
        for i in range(20):
            said += calls.update(race_state(100.5 + i * 0.5, lap=5, sector=self.NEW))
        self.assertEqual(said, [])

    def test_old_news_is_not_said(self):
        calls = PitCalls()
        self.assertEqual(calls.update(race_state(141.0, lap=5, sector=self.NEW)), [])   # 40 s on

    def test_after_a_pit_call_that_is_settling(self):
        calls, said = PitCalls(), []
        calls.update(race_state(98.0, lap=5, until=2))
        for i in range(8):                               # "Box next lap." becomes due at the line
            said += [(98.5 + i * 0.5, w) for w in calls.update(race_state(98.5 + i * 0.5, lap=6, until=1,
                                                                            sector=dict(self.NEW, lap=6, at_s=98.5)))]
        self.assertEqual([w for _, w in said], ["Box next lap. Fuel, 40 litres.", "Fastest sector 2, 31.42."])
        self.assertEqual(said[0][0], said[1][0])         # the same update: the box call first

    def test_switched_off_in_the_pits_and_after_the_finish(self):
        self.assertEqual(PitCalls(sector_calls=False).update(race_state(100.0, sector=self.NEW)), [])
        self.assertEqual(PitCalls().update(race_state(100.0, sector=self.NEW, in_pit=True)), [])
        self.assertEqual(PitCalls().update(race_state(100.0, sector=self.NEW, finished=True)), [])

    def test_in_practice_too(self):
        self.assertEqual(PitCalls().update(race_state(100.0, sector=self.NEW, race=False)),
                         ["Fastest sector 2, 31.42."])


class SectorBestsTests(unittest.TestCase):
    """The tracker fed lap by lap: sectors of 30, 40 and 30 s unless said otherwise."""

    def setUp(self):
        self.sb = SectorBests()
        self.t = 0.0
        self.laps = 0
        self.events = []

    def tick(self, frac, cur=None, last=None, last_lap=None, in_pit=False, **kw):
        self.events += self.sb.update(now=self.t, laps=self.laps, frac=frac, in_pit=in_pit, cur=cur, last=last,
                                      last_lap=last_lap, ends=[0.3, 0.7], lap_start=self.start, **kw)

    def lap(self, s=(30.0, 40.0, 30.0), pit=(False, False, False), **kw):
        """Drive one lap: each sector done, then over the line. `pit`: in the pit lane in that sector."""
        self.start = self.t
        self.t += s[0] / 2
        self.tick(0.15, in_pit=pit[0], **kw)
        self.t += s[0] / 2
        self.tick(0.31, cur=(s[0],), in_pit=pit[0], **kw)
        self.t += s[1]
        self.tick(0.71, cur=(s[0], s[1]), in_pit=pit[1], **kw)
        self.t += s[2] / 2
        self.tick(0.85, cur=(s[0], s[1]), in_pit=pit[2], **kw)
        self.t += s[2] / 2
        self.laps += 1
        self.start = self.t
        self.tick(0.01, last=tuple(s), last_lap=sum(s), in_pit=pit[2])

    def said(self):
        return [(e["sector"], e["time_s"]) for e in self.events]

    def test_the_first_time_in_each_sector_is_not_news(self):
        self.start = 0.0
        self.tick(0.5)                                   # joined part-way round
        self.lap()
        self.lap()
        self.assertEqual(self.said(), [])
        self.assertEqual(self.sb.best, [30.0, 40.0, 30.0])
        self.lap((29.5, 40.5, 29.9))
        self.assertEqual(self.said(), [(1, 29.5), (3, 29.9)])
        self.assertEqual(self.sb.best, [29.5, 40.0, 29.9])
        self.lap((29.6, 39.0, 30.0))
        self.assertEqual(self.said()[-1], (2, 39.0))
        self.assertEqual(self.sb.last_new["lap"], 4)

    def test_the_sector_seen_only_in_part_does_not_count(self):
        self.start = 0.0
        self.t = 5.0
        self.tick(0.1)                                   # joined in sector 1
        self.t = 25.0
        self.tick(0.31, cur=(25.0,))                     # quick, but its start was not seen
        self.assertIsNone(self.sb.best[0])
        self.assertEqual(self.sb.times[0], [])

    def test_pit_lane_sectors_do_not_count(self):
        self.start = 0.0
        self.tick(0.5)
        self.lap()
        self.lap((30.0, 40.0, 20.0), pit=(False, False, True))     # the in-lap: a short pit lane
        self.lap((20.0, 40.0, 30.0), pit=(True, False, False))     # the out-lap
        self.assertEqual(self.said(), [])
        self.assertEqual(self.sb.best, [30.0, 40.0, 30.0])
        self.lap((29.0, 39.0, 29.0), pit=(True, True, True))       # a lap in the pit lane
        self.assertEqual(self.said(), [])

    def test_caution_start_and_an_invalid_lap_do_not_count(self):
        self.start = 0.0
        self.tick(0.5)
        self.lap()
        self.lap()
        self.lap((29.0, 39.0, 29.0), spoiled=True)                 # under a full-course yellow / not racing yet
        self.lap((28.0, 38.0, 28.0), lap_invalid=True)             # the game says the lap will not count
        self.assertEqual(self.said(), [])
        self.assertEqual(self.sb.best, [30.0, 40.0, 30.0])
        self.lap((29.5, 40.0, 30.0))
        self.assertEqual(self.said(), [(1, 29.5)])

    def test_a_lap_invalid_flag_still_up_just_after_the_line_spoils_nothing(self):
        self.start = 0.0
        self.tick(0.5)
        self.lap()
        self.lap()
        self.t += 0.3
        self.tick(0.012, lap_invalid=True)               # the lap before's flag, a moment late
        self.t -= 0.3
        self.lap((29.0, 40.0, 30.0))
        self.assertEqual(self.said(), [(1, 29.0)])

    def test_bad_readings_are_ignored(self):
        self.start = 0.0
        self.tick(0.5)
        self.lap()
        self.lap()
        self.lap()
        self.lap((0.0, 40.0, 30.0))
        self.lap((8.0, 40.0, 30.0))                       # under 30% of the usual 30 s
        self.assertEqual(self.said(), [])
        self.assertEqual(self.sb.best[0], 30.0)
        self.assertEqual(self.sb.times[0], [30.0, 30.0])

    def test_a_bad_first_reading_does_not_stand_as_the_best(self):
        self.start = 0.0
        self.tick(0.5)
        self.lap()                                        # its sector 1 was not all seen
        self.lap((3.0, 40.0, 30.0))                       # the first that counts: nothing yet to tell it is bad by
        self.assertEqual(self.sb.best[0], 3.0)
        self.lap()
        self.assertEqual(self.said(), [])
        self.assertEqual(self.sb.best[0], 30.0)
        self.lap()
        self.assertEqual(self.said(), [])
        self.lap((29.8, 40.0, 30.0))
        self.assertEqual(self.said(), [(1, 29.8)])

    def test_sector_3_waits_for_the_lap_times_of_the_lap_just_done(self):
        self.start = 0.0
        self.tick(0.5)
        self.lap()
        self.lap()
        self.start = self.t
        self.t += 30.1
        self.tick(0.31, cur=(30.1,))
        self.t += 40.1
        self.tick(0.71, cur=(30.1, 40.1))
        self.t += 25.0
        self.laps += 1
        self.start = self.t
        # Over the line, but the game still shows the lap before's times for a moment.
        self.tick(0.01, last=(30.0, 40.0, 30.0), last_lap=100.0)
        self.assertEqual(self.said(), [])
        self.t += 0.2
        self.tick(0.012, last=(30.1, 40.1, 25.0), last_lap=95.2)   # now they are there
        self.assertEqual(self.said(), [(3, 25.0)])

    def test_a_best_by_less_than_a_hundredth_said_is_kept_but_not_said_again(self):
        self.start = 0.0
        self.tick(0.5)
        self.lap((30.0, 35.329, 30.0))
        self.lap((30.0, 35.329, 30.0))
        self.lap((30.0, 35.328, 30.0))                  # quicker, but "35.33" again
        self.assertEqual(self.said(), [])
        self.assertEqual(self.sb.best[1], 35.328)
        self.lap((30.0, 35.325, 30.0))                    # "35.33" still (halves up): not news
        self.lap((30.0, 35.324, 30.0))                    # "35.32": said
        self.assertEqual(self.said(), [(2, 35.32)])

    def test_the_time_said_is_rounded_once_from_the_real_time(self):
        self.start = 0.0
        self.tick(0.5)
        self.lap((30.0, 34.7, 30.0))
        self.lap((30.0, 34.7, 30.0))
        self.lap((30.0, 34.664906327752135, 30.0))
        self.assertEqual(self.said(), [(2, 34.66)])       # not 34.665 rounded up again to 34.67
        self.assertEqual(sector_words(2, self.events[-1]["time_s"]), "Fastest sector 2, 34.66.")

    def test_sector_2_not_taken_when_sector_1_changed_under_it(self):
        # A source showing the lap before's sector times until each is done again: sector 1 is
        # taken stale, then changes; sectors 1 + 2 still the lap before's give a false sector 2.
        self.start = 0.0
        self.tick(0.5)
        self.lap()
        self.lap()
        self.start = self.t
        self.t += 29.97
        self.tick(0.3, cur=(30.0, 40.0))                  # the lap before's, still showing
        self.t += 1.03
        self.tick(0.31, cur=(31.0, 39.0))                 # sector 1 now done in 31.0; 70.0 still the old total
        self.t += 40.0
        self.tick(0.71, cur=(31.0, 39.0))
        self.assertEqual(self.said(), [])
        self.assertEqual(self.sb.best[1], 40.0)
        self.assertEqual(self.sb.times[1], [40.0, 40.0])

    def test_sectors_from_the_lap_times_when_a_source_has_none_during_the_lap(self):
        self.start = 0.0
        self.tick(0.5)
        for s in ((30.0, 40.0, 30.0), (30.2, 40.2, 30.2), (30.3, 39.5, 30.3)):
            self.start = self.t
            self.t += sum(s) / 2
            self.tick(0.5)
            self.t += sum(s) / 2
            self.laps += 1
            self.start = self.t
            self.tick(0.01, last=s, last_lap=sum(s))
        self.assertEqual(self.said(), [(2, 39.5)])


class EngineerTests(unittest.TestCase):
    def test_bests_reset_with_a_new_session(self):
        # The App makes a new Engineer (and PitCalls) whenever the source's session changes.
        sim = Simulator(race_minutes=30, seed=3)
        seen = {}

        class Source:
            n = 0
            session_id = 1

            def poll(self):
                self.n += 1
                if self.n == 1500:
                    seen["before"] = app.engineer.sectors.best[:]
                    self.session_id = 2                  # the game loaded another session
                if self.n == 1501:
                    seen["after"] = app.engineer.sectors.best[:]
                    seen["state_after"] = app.engineer.update(sim.snapshot())["player"]["best_sectors"]
                    raise _EndLoop
                sim.step(0.5)
                return sim.snapshot()

            def track_outline(self):
                return sim.track_outline()

        app = App(Source, log_dir=None, use_claude=False, hz=100000.0)
        app.speaker = QuietSpeaker(on=False)
        with self.assertRaises(_EndLoop):
            app.run_forever()
        self.assertTrue(all(seen["before"]))
        self.assertEqual(seen["after"], [None, None, None])
        self.assertEqual(seen["state_after"], [None, None, None])

    def test_the_app_passes_the_switches_to_pit_calls(self):
        sim = Simulator(race_minutes=30, seed=3)

        class Source:
            def poll(self):
                return sim.snapshot()

            def track_outline(self):
                return sim.track_outline()

        app = App(Source, log_dir=None, use_claude=False, gap_calls=False, sector_calls=False)
        self.assertEqual((app.calls.gap_calls, app.calls.sector_calls), (False, False))
        # With the radio's lap call on (the default) the gaps are said in it, not in a gap call of the pit calls.
        app = App(Source, log_dir=None, use_claude=False)
        self.assertEqual((app.calls.gap_calls, app.calls.sector_calls, app.radio.gap_calls), (False, True, True))
        app = App(Source, log_dir=None, use_claude=False, radio_calls={"lap": False})
        self.assertEqual((app.calls.gap_calls, app.calls.sector_calls), (True, True))

    def test_rivals_say_how_many_laps_apart(self):
        sim = Simulator(race_minutes=30, seed=3)
        eng = Engineer(log_dir=None)
        for _ in range(600):
            sim.step(0.5)
            state = eng.update(sim.snapshot())
        for side in ("ahead", "behind"):
            r = state["rivals"][side]
            if r:
                self.assertIn(r["laps_apart"], (0, 1, 2, 3))
        self.assertIs(state["session"]["race"], True)


def simulated_race(seed=5, minutes=60, session=None, lock=True):
    """A simulated race with the Engineer, and two PitCalls on the same states: one with every
    call, one with the pit calls only. Returns (said with all calls, said pit calls only, laps pitted),
    each call as (lap, session time, words)."""
    sim = Simulator(race_minutes=minutes, seed=seed)
    eng = Engineer(log_dir=None, tyre_sets=4)
    every, pit_only = PitCalls(), PitCalls(gap_calls=False, sector_calls=False)
    said, plain, pitted, was = [], [], [], False
    while not sim.finished:
        sim.step(0.5)
        snap = sim.snapshot()
        if session is not None:
            snap = replace(snap, extra=dict(snap.extra, session=session))
        state = eng.update(snap)
        sim.follow(eng.orders)
        p = state["player"]
        if lock and p["lap"] >= 3 and state["guide"] is None and state["plans"]:
            eng.select_plan(state["plans"][0]["id"])
        t = state["session"]["elapsed_s"]
        said += [(p["lap"], t, w) for w in every.update(state)]
        plain += [(p["lap"], t, w) for w in pit_only.update(state)]
        if p["in_pit"] and not was:
            pitted.append(p["lap"])
        was = p["in_pit"]
    return said, plain, pitted, state


class SimulatedRaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.said, cls.plain, cls.pitted, cls.last = simulated_race()

    def test_pit_calls_are_never_delayed_by_the_other_calls(self):
        self.assertTrue(self.pitted)
        pit_calls = [c for c in self.said if not c[2].startswith(INFO)]
        self.assertEqual(pit_calls, self.plain)          # the same words, on the same lap, at the same moment
        self.assertTrue(any(w.startswith("Box this lap.") for _, _, w in pit_calls))

    def test_the_gaps_once_a_lap_never_on_a_stop_lap(self):
        gaps = [(lap, t) for lap, t, w in self.said if w.startswith("Gap ")]
        laps = [lap for lap, _ in gaps]
        self.assertEqual(len(laps), len(set(laps)))      # at most once a lap
        self.assertGreater(len(laps), 15)                # and on most laps of a 33-lap race
        self.assertGreaterEqual(min(laps), 2)            # never on the opening lap
        for stop in self.pitted:                         # not on the in-lap, the lap before it, nor the out-lap
            for lap in (stop - 1, stop, stop + 1):
                self.assertNotIn(lap, laps)
        for lap, t, w in self.said:
            self.assertRegex(w, SPOKEN)

    def test_new_best_sectors_each_said_once_and_each_quicker(self):
        sectors = [(lap, w) for lap, _, w in self.said if w.startswith("Fastest sector")]
        self.assertTrue(sectors)
        self.assertEqual(len(sectors), len(set(sectors)))
        best = {}
        for lap, w in sectors:
            n, secs = re.match(r"Fastest sector (\d), (\d+\.\d\d)\.$", w).groups()
            self.assertLess(float(secs), best.get(n, 999.0), w)
            best[n] = float(secs)
        for i, b in enumerate(self.last["player"]["best_sectors"]):
            if str(i + 1) in best:
                self.assertAlmostEqual(best[str(i + 1)], b, delta=0.006)

    def test_in_practice_only_the_sectors(self):
        said, _, _, _ = simulated_race(minutes=20, session=1, lock=False)
        self.assertFalse([w for _, _, w in said if w.startswith("Gap ")])
        self.assertTrue([w for _, _, w in said if w.startswith("Fastest sector")])


class RunOptionsTests(unittest.TestCase):
    def test_options_reach_the_app(self):
        import run
        seen = {}

        class FakeApp:
            def __init__(self, make_source, **kw):
                seen.update(kw)

        class Out(io.StringIO):
            def reconfigure(self, **kw):
                pass

        old = (run.App, run.serve, sys.argv)
        run.App, run.serve = FakeApp, lambda *a, **k: None      # nothing is started, no port is opened
        try:
            with contextlib.redirect_stdout(Out()), contextlib.redirect_stderr(io.StringIO()):
                for argv, want in ((["--gap-calls", "off"], (False, True)), (["--sector-calls", "off"], (True, False)),
                                   ([], (True, True))):
                    seen.clear()
                    sys.argv = ["run.py", "--source", "sim", "--no-claude", "--voice", "off", *argv]
                    run.main()
                    self.assertEqual((seen["gap_calls"], seen["sector_calls"]), want, argv)
                sys.argv = ["run.py", "--gap-calls", "maybe"]
                with self.assertRaises(SystemExit) as cm:
                    run.main()
                self.assertEqual(cm.exception.code, 2)            # refused at start-up
        finally:
            run.App, run.serve, sys.argv = old

    def test_help_says_the_calls_fall_behind_in_the_sped_up_simulator(self):
        import run

        class Out(io.StringIO):
            def reconfigure(self, **kw):
                pass

        old = sys.argv
        out = Out()
        try:
            sys.argv = ["run.py", "--help"]
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
                run.main()
        finally:
            sys.argv = old
        text = " ".join(out.getvalue().split())
        for option in ("--gap-calls", "--sector-calls"):
            part = text.split(option + " {on,off}")[-1].split(" --")[0]    # its line in the options list
            self.assertIn("simulator", part, option)


if __name__ == "__main__":
    unittest.main()
