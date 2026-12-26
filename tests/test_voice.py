"""The voice: British number wording, urgent and info calls, the queue's rules, the Piper helper
and the fall-back to the Windows voice, the options and the saved choice, /api/voice and the page.

Nothing here makes a sound. The players are fakes, and the real helper (and the Windows voice) run
only with RACE_ENGINEER_VOICE_DRYRUN set, which writes WAV files to a temporary folder instead.
"""
from __future__ import annotations

import argparse
import array
import ast
import contextlib
import io
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import voice
from race_engineer.pitcalls import (Call, PitCalls, gap_words, ratio_words, rejoin_words, sector_words,
                                    take_words, tyre_warning_words)
from race_engineer.server import App
from race_engineer.simulator import Simulator
from race_engineer.voice import (Announcer, Line, PiperVoice, Speaker, number_words, spoken, windows_rate)
from test_gap_sector_calls import race_state, rival
from test_pitcalls import FakeWindows, QuietSpeaker, make_state

PIPER, _ = voice.find_piper(ROOT, packaged=False)


def wait_until(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


# -- the wording ----------------------------------------------------------------------------------

class WordingTests(unittest.TestCase):
    def test_the_examples(self):
        for text, said in (
                ("Fuel ratio 0.95.", "Fuel ratio nought point ninety-five."),
                ("Rejoin P14.", "Rejoin P fourteen."),
                ("Rejoin P5 in class.", "Rejoin P five in class."),
                ("Fastest sector 2, 31.42.", "Fastest sector two, thirty-one point four two."),
                ("Fastest sector 3, 1 minute 2.35.", "Fastest sector three, one minute two point three five."),
                ("Gap ahead 2.4 seconds.", "Gap ahead two point four seconds."),
                ("Energy to 85 percent.", "Energy to eighty-five percent."),
                ("Energy to 85%.", "Energy to eighty-five percent."),
                ("Fuel, 64 litres.", "Fuel, sixty-four litres."),
                ("Box in 3 laps.", "Box in three laps."),
                ("#93", "car ninety-three"),
                ("Watch #7 behind.", "Watch car seven behind.")):
            self.assertEqual(spoken(text), said, text)

    def test_numbers(self):
        for n, words in ((0, "nought"), (7, "seven"), (13, "thirteen"), (20, "twenty"), (21, "twenty-one"),
                         (99, "ninety-nine"), (100, "one hundred"), (101, "one hundred and one"),
                         (120, "one hundred and twenty"), (1000, "one thousand"), (1005, "one thousand and five"),
                         (2350, "two thousand three hundred and fifty"), (-3, "minus three")):
            self.assertEqual(number_words(n), words)
        self.assertEqual(spoken("Set 1.05."), "Set one point nought five.")
        self.assertEqual(spoken("Fuel ratio 0.90."), "Fuel ratio nought point ninety.")

    def test_a_trailing_nought_is_not_said(self):
        # Race radio says "eight seconds" and "one point two", not "eight point nought" or "one
        # point two nought"; a nought inside the figures is still said ("one point nought five").
        for text, said in (("Gap behind 8.0 seconds.", "Gap behind eight seconds."),
                           ("Gap behind 3.0 seconds.", "Gap behind three seconds."),
                           ("Gap ahead 92.0 seconds.", "Gap ahead ninety-two seconds."),
                           ("Set 1.20.", "Set one point two."),
                           ("Fastest sector 2, 34.60.", "Fastest sector two, thirty-four point six."),
                           ("Fastest sector 3, 9.50.", "Fastest sector three, nine point five."),
                           ("Fastest sector 1, 20.00.", "Fastest sector one, twenty."),
                           ("Fastest sector 2, 2 minutes 5.50.", "Fastest sector two, two minutes five point five."),
                           ("Set 1.05.", "Set one point nought five."),
                           ("Fuel ratio 0.05.", "Fuel ratio nought point nought five.")):
            self.assertEqual(spoken(text), said, text)

    def test_car_is_not_said_twice(self):
        for text, said in (("car #93", "car ninety-three"), ("Car #93 is close.", "Car ninety-three is close."),
                           ("car#7", "car seven"), ("#93", "car ninety-three"),
                           ("Watch #7 behind.", "Watch car seven behind.")):
            self.assertEqual(spoken(text), said, text)
        self.assertEqual(spoken("Fuel, 100 litres."), "Fuel, one hundred litres.")
        self.assertEqual(spoken("Cannot reach lap 12."), "Cannot reach lap twelve.")

    def every_call(self):
        """One of every kind of line PitCalls (and the voice check) can say, made by the code that makes them."""
        takes = [{"add_l": 64.4, "energy_to_pct": 85, "new_tyres": True},
                 {"add_l": 1.0, "new_tyres": False}, {"add_l": 0.2},
                 {"fuel_ratio": 0.95, "energy_to_pct": 100, "new_tyres": False},
                 {"add_l": 112.0, "energy_to_pct": 7, "new_tyres": None}]
        lines = ["Box in 3 laps.", "Box next lap.", "Box, box. Box this lap.",
                 "Box now. Not enough fuel to complete another lap.",
                 "Box now. Not enough energy to complete another lap.",
                 f"Fuel ratio too low. Set {ratio_words(1.2)}.", f"Fuel ratio too low. Set {ratio_words(0.9)}.",
                 "The front left tyre has failed. Box this lap.",
                 "The front left and rear right tyres have failed. Box this lap.",
                 "Tyre warning. The rear left is nearly at the wear limit.",
                 "Tyre warning. The one tyre is nearly at the wear limit.",
                 tyre_warning_words({"worst_wheel": "RL", "tread_pct": [61.0, 58.2, 27.4, 40.0], "threshold_pct": 25.0}),
                 tyre_warning_words({"worst_wheel": "FL", "threshold_pct": 25.0}),
                 "Race engineer voice check. Box this lap."]
        for take in takes:
            for rejoin in (None, {"place": 14, "class_place": 5}, {"place": 1, "class_place": 1}):
                t = dict(take, rejoin=rejoin)
                for multi in (False, True):
                    lines.append(" ".join(w for w in ("Box this lap.", "Driver change.", take_words(t),
                                                      rejoin_words(t, multi)) if w))
        for ahead, behind in ((2.4, 1.8), (12.06, None), (None, 1.05), (59.95, 3.0)):
            words = gap_words({"ahead": rival(ahead) if ahead else None, "behind": rival(behind) if behind else None})
            if words:
                lines.append(words)
        for sector, t in ((1, 9.5), (2, 31.42), (3, 59.996), (3, 62.35), (2, 125.5), (1, 20.0)):
            lines.append(sector_words(sector, t))
        return lines

    def test_every_call_is_said_in_words(self):
        for line in self.every_call():
            said = spoken(voice.plain(line))
            self.assertNotRegex(said, r"\d", line)                  # no figure left for a voice to guess at
            self.assertRegex(said, r"^[A-Za-z .,'-]+$", line)
        self.assertEqual(spoken(take_words({"fuel_ratio": 0.95, "energy_to_pct": 85, "new_tyres": False})),
                         "Energy to eighty-five percent. Fuel ratio nought point ninety-five. Keep These Tyres.")
        self.assertEqual(spoken(take_words({"add_l": 1.0})), "Fuel, one litre.")
        self.assertEqual(spoken(sector_words(3, 62.35)), "Fastest sector three, one minute two point three five.")

    def test_the_screen_keeps_the_figures(self):
        sp = QuietSpeaker()
        sp.say("Fuel ratio too low. Set 0.95.")
        self.assertEqual(sp.status()["last"], "Fuel ratio too low. Set 0.95.")
        self.assertEqual(sp.lines[0].text, "Fuel ratio too low. Set nought point ninety-five.")

    def test_a_fuel_ratio_keeps_both_places_as_the_game_shows_it(self):
        # The game's pit menu shows the ratio to two places, and the driver reads it that way: "0.60"
        # is "nought point sixty", not "nought point six".
        for text, said in (("Fuel ratio 0.60.", "Fuel ratio nought point sixty."),
                           ("Fuel ratio 0.95.", "Fuel ratio nought point ninety-five."),
                           ("Fuel ratio 0.82.", "Fuel ratio nought point eighty-two."),
                           ("Fuel ratio 1.05.", "Fuel ratio one point nought five."),
                           ("Fuel ratio 1.20.", "Fuel ratio one point twenty."),
                           ("Fuel ratio 0.05.", "Fuel ratio nought point nought five."),
                           ("Fuel ratio too low. Set 0.60.", "Fuel ratio too low. Set nought point sixty."),
                           ("Fuel ratio measured: 0.88.", "Fuel ratio measured: nought point eighty-eight.")):
            self.assertEqual(spoken(text), said, text)
        # The whole countdown call: the energy's laps and the litres are whole numbers as ever.
        self.assertEqual(spoken("Box in 5 laps. Energy to 100 percent, 30 laps. Fuel ratio 0.82. 82 litres. "
                                "All New Mediums."),
                         "Box in five laps. Energy to one hundred percent, thirty laps. Fuel ratio nought point "
                         "eighty-two. eighty-two litres. All New Mediums.")
        # The data run's ratio line: what the car needs, what it is on and what to set, each to two places.
        self.assertEqual(spoken("This car needs fuel ratio 0.82. You are on 0.60: the fuel runs out before the "
                                "energy. Set 0.82 at the stop. All New Mediums."),
                         "This car needs fuel ratio nought point eighty-two. You are on nought point sixty: the "
                         "fuel runs out before the energy. Set nought point eighty-two at the stop. All New Mediums.")
        self.assertEqual(spoken("This car needs fuel ratio 0.82. You are on 0.80: right."),
                         "This car needs fuel ratio nought point eighty-two. You are on nought point eighty: right.")
        self.assertEqual(spoken("You are on 0.60 laps."), "You are on nought point six laps.")   # (no ratio line)
        # Only in a line about the ratio: any other figure is said place by place, as before.
        self.assertEqual(spoken("Set 1.20."), "Set one point two.")
        self.assertEqual(spoken("Gap ahead 0.95 seconds."), "Gap ahead nought point nine five seconds.")
        # ... and in a line about the ratio, only the ratio: another figure is said as ever.
        self.assertEqual(spoken("Fuel ratio 0.82. Gap 1.25 seconds."),
                         "Fuel ratio nought point eighty-two. Gap one point two five seconds.")
        self.assertEqual(spoken("Fuel ratio 1.00."), "Fuel ratio one point nought nought.")

    def test_windows_rate_for_each_speed(self):
        self.assertEqual(windows_rate(0.85), 1)                     # as the Windows voice always was
        self.assertEqual([windows_rate(s) for s in (0.6, 0.75, 1.0, 1.3)], [-2, 0, 2, 5])


# -- urgent and info calls ------------------------------------------------------------------------

class UrgencyTests(unittest.TestCase):
    def test_pit_calls_are_urgent_gaps_and_sectors_are_not(self):
        calls, said = PitCalls(), []
        for i in range(11):
            said += calls.update(make_state(lap=7, t=100 + i * 0.5))
        self.assertEqual(said, ["Box in 3 laps. Energy to 100 percent. Fuel, 62 litres. All New Tyres."])
        self.assertIsInstance(said[0], Call)
        self.assertTrue(said[0].urgent)
        tyres = {"laps_left": None, "worst_wheel": None, "sets_used": 1, "failed": ["FL"]}
        failed = []
        calls = PitCalls()
        for i in range(11):
            failed += calls.update(make_state(lap=7, tyres=tyres, t=50 + i * 0.5))
        self.assertTrue(all(c.urgent for c in failed) and failed)
        sector = {"lap": 5, "sector": 2, "time_s": 31.42, "at_s": 100.0}
        calls = PitCalls()
        calls.update(race_state(90.0, lap=5))
        out = calls.update(race_state(100.0, lap=5, sector=sector))
        self.assertEqual(out, ["Fastest sector 2, 31.42."])
        self.assertFalse(out[0].urgent)
        calls, gaps = PitCalls(), []
        calls.update(race_state(0.0, lap=4))
        for i in range(30):
            gaps += calls.update(race_state(100.0 + i * 0.5, lap=5))
        self.assertTrue(gaps and all(g.startswith("Gap ") and not g.urgent for g in gaps))

    def test_a_whole_race_marks_every_call(self):
        sim = Simulator(race_minutes=40, seed=5)
        from race_engineer.engineer import Engineer
        eng, calls, said = Engineer(log_dir=None, tyre_sets=4), PitCalls(), []
        while not sim.finished:
            sim.step(0.5)
            state = eng.update(sim.snapshot())
            sim.follow(eng.orders)
            if state["player"]["lap"] >= 3 and state["guide"] is None and state["plans"]:
                eng.select_plan(state["plans"][0]["id"])
            said += calls.update(state)
        self.assertTrue(any(w.startswith("Box this lap") for w in said))
        for w in said:
            self.assertEqual(w.urgent, not w.startswith(("Gap ", "Fastest sector")), w)

    def test_the_app_passes_the_urgency_to_the_speaker(self):
        sim = Simulator(race_minutes=30, seed=3)
        heard = []

        class Source:
            n = 0

            def poll(self):
                self.n += 1
                if self.n > 3:
                    raise _End
                sim.step(2.0)
                return sim.snapshot()

            def track_outline(self):
                return sim.track_outline()

        class Calls:
            def update(self, state, voice_free=True, speaker_free=None):
                return [Call("Gap ahead 2.4 seconds.", urgent=False), Call("Box this lap.", urgent=True)]

        class Ear(QuietSpeaker):
            def say(self, text, urgent=True, even_if_off=False, **kw):
                heard.append((text, urgent))

        app = App(Source, log_dir=None, use_claude=False, hz=1000.0)
        app.speaker = Ear(on=False)
        app.calls = Calls()
        with self.assertRaises(_End):
            app.run_forever()
        self.assertEqual(heard[:2], [("Gap ahead 2.4 seconds.", False), ("Box this lap.", True)])


class _End(BaseException):
    pass


# -- the queue's rules ----------------------------------------------------------------------------

class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class FakePlayer:
    """Plays nothing: 'plays' a line for 1 s of the fake clock per word."""

    def __init__(self, clock, fail_on=()):
        self.clock, self.fail_on = clock, set(fail_on)
        self.started, self.stopped = [], 0
        self.until = 0.0

    def prepare(self, line):
        if line.text in self.fail_on:
            raise RuntimeError("cannot make it")
        return line

    def start(self, line):
        self.started.append(line.text)
        self.until = self.clock() + len(line.text.split())

    def busy(self):
        return self.clock() < self.until

    def stop(self):
        self.stopped += 1
        self.until = 0.0


class AnnouncerTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.player = FakePlayer(self.clock, fail_on={"broken"})
        self.events = []
        self.ann = Announcer(self.player, clock=self.clock, thread=False,
                             on_event=lambda line, status, info: self.events.append((line.text, status)))

    def add(self, text, urgent):
        self.ann.add(Line(text, urgent, self.clock()))

    def run_for(self, seconds, step=0.25):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.ann.pump()
            self.clock.t += step
        self.ann.pump()

    def test_an_urgent_call_cuts_off_an_info_line_and_drops_the_waiting_ones(self):
        self.add("gap ahead two point four seconds", False)
        self.ann.pump()                                            # the gap line is being said
        self.add("fastest sector two", False)                      # waiting behind it
        self.clock.t += 1.0
        self.add("box now", True)
        self.assertEqual(self.player.stopped, 1)
        self.run_for(5)
        self.assertEqual(self.player.started, ["gap ahead two point four seconds", "box now"])
        self.assertIn(("gap ahead two point four seconds", "interrupted"), self.events)
        self.assertIn(("fastest sector two", "dropped"), self.events)

    def test_an_urgent_call_never_cuts_off_another(self):
        self.add("box this lap fuel sixty litres", True)
        self.ann.pump()
        self.clock.t += 1.0
        self.add("the front left tyre has failed", True)
        self.assertEqual(self.player.stopped, 0)
        self.run_for(20)
        self.assertEqual(self.player.started, ["box this lap fuel sixty litres", "the front left tyre has failed"])
        self.assertEqual([s for _, s in self.events].count("done"), 2)

    def test_an_info_line_older_than_eight_seconds_is_dropped(self):
        self.add("box this lap energy to eighty five percent new tyres", True)    # 9 s long
        self.ann.pump()
        self.add("gap ahead two point four seconds", False)
        self.run_for(12)
        self.assertEqual(self.player.started, ["box this lap energy to eighty five percent new tyres"])
        self.assertIn(("gap ahead two point four seconds", "dropped"), self.events)

    def test_an_info_line_not_too_old_waits_its_turn(self):
        self.add("box next lap", True)                              # 3 s
        self.ann.pump()
        self.add("gap ahead two seconds", False)
        self.run_for(10)
        self.assertEqual(self.player.started, ["box next lap", "gap ahead two seconds"])

    def test_info_lines_after_an_urgent_one_are_kept(self):
        self.add("box now", True)
        self.add("fastest sector one", False)
        self.run_for(6)
        self.assertEqual(self.player.started, ["box now", "fastest sector one"])

    def test_a_line_that_fails_does_not_stop_the_next(self):
        self.add("broken", True)
        self.add("box now", True)
        self.run_for(4)
        self.assertEqual(self.player.started, ["box now"])
        self.assertIn(("broken", "error"), self.events)

    def test_an_info_line_being_made_when_an_urgent_one_comes_is_not_started(self):
        ann, player = self.ann, self.player
        real = player.prepare

        def slow(line):
            if line.text == "gap behind three seconds":
                ann.add(Line("box now", True, self.clock()))          # arrives while the gap line is made
            return real(line)

        player.prepare = slow
        self.add("gap behind three seconds", False)
        self.run_for(4)
        self.assertEqual(player.started, ["box now"])
        self.assertIn(("gap behind three seconds", "dropped"), self.events)

    def test_the_thread_runs_the_same_rules(self):
        player = FakePlayer(time.monotonic)
        ann = Announcer(player)
        self.addCleanup(ann.close)
        ann.add(Line("one two", True, time.monotonic()))
        self.assertTrue(wait_until(lambda: player.started == ["one two"]))


# -- the Piper helper, faked: only the voice chosen speaks ------------------------------------------------------

class FakeHelper:
    """A stand-in for the helper process: what was sent to it, and what it says back."""

    def __init__(self, broken=False):
        self.sent, self.broken, self.killed = [], broken, False
        self._q = queue.Queue()
        self.stdin = self
        self.stdout = iter(self._q.get, None)
        self.stderr = iter(())

    def write(self, data):
        if self.broken:
            raise OSError("pipe closed")
        self.sent.append(json.loads(data))

    def flush(self):
        pass

    def close(self):
        self._q.put(None)

    def reply(self, obj):
        self._q.put((json.dumps(obj) + "\n").encode())

    def die(self):
        self._q.put(None)

    def kill(self):
        self.killed = True
        self._q.put(None)

    def poll(self):
        return None


class Recorder(QuietSpeaker):
    """A Speaker with a faked helper, whose Windows voice is a list."""

    def __init__(self, clock, helpers, **kw):
        self.helpers = helpers
        self.popens = 0

        def popen(*a, **k):
            self.popens += 1
            h = helpers.pop(0)
            if isinstance(h, Exception):
                raise h
            self.helper = h
            return h

        piper = PiperVoice(["fake-helper"], popen=popen, clock=clock, timers=False)
        Speaker.__init__(self, on=True, windows=FakeWindows(), piper=piper, clock=clock, **kw)
        self.lines = []


class ChosenVoiceTests(unittest.TestCase):
    """Only the voice chosen speaks. The Piper helper loading, stopped or stuck: its lines are kept and
    said by it once it is back, and the Windows voice never says one."""

    def setUp(self):
        self.clock = Clock()

    def speaker(self, *helpers, engine="piper", **kw):
        sp = Recorder(self.clock, list(helpers), engine=engine, **kw)
        self.events = []
        sp.on_event = lambda line, status, info: self.events.append((line.text, status, info.get("why")))
        self.addCleanup(sp.close)
        return sp

    def is_ready(self, sp):
        sp.helper.reply({"ready": True, "load_s": 0.7})
        self.assertTrue(wait_until(lambda: sp.piper.state == "ready"))

    def ready(self, sp):
        sp.warm()
        self.is_ready(sp)

    def taken(self, sp, *ids):
        for i in ids:
            sp.helper.reply({"id": i, "status": "queued"})
        self.assertTrue(wait_until(lambda: all(sp.piper._pending[i]["acked"] for i in ids)))

    def after(self, sp, seconds):
        self.clock.t += seconds
        sp.piper.check()

    @staticmethod
    def said(helper):
        return [m["say"] for m in helper.sent if "say" in m]

    def test_with_the_helper_ready_the_lines_go_to_it(self):
        sp = self.speaker(FakeHelper())
        self.ready(sp)
        self.assertTrue(sp.say("Fuel ratio too low. Set 0.95."))
        self.assertEqual(sp.helper.sent, [{"id": 1, "say": "Fuel ratio too low. Set nought point ninety-five.",
                                           "speaker": "p254", "speed": 0.85, "urgent": True}])
        self.assertEqual(sp.lines, [])
        st = sp.status()
        self.assertEqual((st["engine"], st["helper"], st["waiting"]), ("piper", "ready", None))
        self.assertEqual(st["engines"], ["piper", "windows"])

    def test_auto_is_windows_only_where_piper_is_not_installed(self):
        sp = QuietSpeaker()                                       # no Piper installed
        with self.assertRaises(ValueError):
            sp.set_engine("piper")
        sp.set_engine("auto")
        self.assertEqual(sp.engine, "windows")
        sp.say("Box now.")
        self.assertEqual(len(sp.lines), 1)
        self.assertEqual(sp.status()["engines"], ["windows"])

    def test_piper_chosen_and_not_there_is_no_voice_at_all(self):
        sp = QuietSpeaker(engine="piper")                         # chosen earlier, its folder since removed
        self.assertFalse(sp.available)
        self.assertFalse(sp.say("Box now."))
        self.assertEqual((sp.lines, sp.engine, sp.last), ([], "piper", "Box now."))
        self.assertIn("not installed", sp.status()["piper_problem"])

    def test_lines_while_it_loads_are_said_by_it_once_loaded(self):
        sp = self.speaker(FakeHelper())
        sp.warm()
        sp.say("Box in 3 laps.")
        sp.say("Box next lap.")
        self.assertIn("loading", sp.status()["waiting"])
        self.assertFalse(sp.free())
        self.assertTrue(sp.urgent_busy())
        self.assertEqual(sp.helper.sent, [])
        self.is_ready(sp)
        self.assertTrue(wait_until(lambda: len(self.said(sp.helper)) == 2))
        self.assertEqual(self.said(sp.helper), ["Box in three laps.", "Box next lap."])
        self.assertEqual((sp.lines, sp.status()["waiting"]), ([], None))

    def test_a_crash_mid_call_the_helper_comes_back_and_says_it(self):
        first, second = FakeHelper(), FakeHelper()
        sp = self.speaker(first, second)
        self.ready(sp)
        sp.say("Box this lap. Fuel, 64 litres.", urgent=True)
        self.taken(sp, 1)
        first.die()
        self.assertTrue(wait_until(lambda: sp.piper.state == "failed" and sp._held))
        self.after(sp, 0.5)                                        # the watch's next look: started at once
        self.assertEqual((sp.popens, sp.piper.state), (2, "starting"))
        self.is_ready(sp)
        self.assertTrue(wait_until(lambda: self.said(second)))
        self.assertEqual(self.said(second), ["Box this lap. Fuel, sixty-four litres."])
        self.assertEqual(sp.lines, [])
        self.assertEqual([s for _, s, _ in self.events], ["queued", "held", "queued"])

    def test_a_helper_taking_lines_and_not_saying_them_is_started_again(self):
        for kw, limit in (({"urgent": True}, 8.0), ({"urgent": False, "priority": voice.TRAFFIC, "stale_s": 20.0}, 8.0),
                          ({"urgent": False, "stale_s": 20.0}, 12.0)):
            with self.subTest(kw):
                first, second = FakeHelper(), FakeHelper()
                sp = self.speaker(first, second)
                self.ready(sp)
                sp.say("Box this lap.", **kw)
                self.taken(sp, 1)
                self.after(sp, limit - 0.1)
                self.assertEqual(sp.piper.state, "ready")         # slow is not stopped
                self.after(sp, 0.2)
                self.assertEqual(sp.piper.state, "failed")
                self.assertTrue(first.killed)
                self.after(sp, 0.5)
                self.is_ready(sp)
                self.assertTrue(wait_until(lambda: self.said(second) == ["Box this lap."]))
                self.assertEqual(sp.lines, [])

    def test_an_urgent_line_behind_a_slow_info_line_has_its_own_time(self):
        sp = self.speaker(FakeHelper())
        self.ready(sp)
        sp.say("Gap ahead 2.4 seconds.", urgent=False)
        self.taken(sp, 1)
        self.after(sp, 3.5)
        sp.say("Box this lap.", urgent=True)
        self.taken(sp, 2)
        self.after(sp, 7.9)                                        # 11.4 s after the info line
        self.assertEqual(sp.piper.state, "ready")
        self.after(sp, 0.2)
        self.assertEqual(sp.piper.state, "failed")
        self.assertEqual([h.text for h in sp._held], ["Box this lap."])    # the old gap line is not kept

    def test_a_line_waiting_too_long_is_dropped_not_said_late(self):
        sp = self.speaker(FakeHelper())
        sp.warm()
        sp.say("Gap ahead 2.4 seconds.", urgent=False, stale_s=3.0)
        sp.say("Fuel for 8 laps.", urgent=False)
        self.clock.t += 5.0
        self.is_ready(sp)
        self.assertTrue(wait_until(lambda: self.said(sp.helper)))
        self.assertEqual(sp.helper.sent, [{"id": 2, "say": "Fuel for eight laps.", "speaker": "p254", "speed": 0.85,
                                           "urgent": False, "stale_s": 3.0}])    # what is left of its 8 s
        self.assertIn(("Gap ahead two point four seconds.", "dropped", "stale"), self.events)

    def test_the_lines_kept_follow_the_rules_of_waiting_lines(self):
        sp = self.speaker(FakeHelper())
        sp.warm()
        sp.say("Gap ahead 2.4 seconds.", urgent=False)
        sp.say("Hypercar, 3 seconds.", urgent=False, priority=voice.TRAFFIC, tag="traffic")
        sp.say("Hypercar, 1 second.", urgent=False, priority=voice.TRAFFIC, tag="traffic")
        sp.say("Box, box. Box this lap.", urgent=True, until={"lap": 12, "at": 12.9, "track": True})
        sp.say("Box in 3 laps.", urgent=True)
        self.assertEqual([h.id for h in sp._held], [4, 5, 3])      # urgent first, in their order
        self.assertEqual({(s, w) for _, s, w in self.events if s == "dropped"},
                         {("dropped", "an urgent call came"), ("dropped", "a newer call came")})
        sp.set_moment({"lap": 12, "frac": 0.95, "in_pit": False})  # past the pit entry
        self.assertEqual([h.id for h in sp._held], [5, 3])
        sp.clear()                                                 # a new session
        self.assertEqual(sp._held, [])
        self.assertIn(("Box in three laps.", "dropped", "session over"), self.events)
        self.is_ready(sp)
        self.assertEqual(self.said(sp.helper), [])

    def test_one_line_it_cannot_say_is_tried_three_times_and_dropped(self):
        sp = self.speaker(FakeHelper())
        self.ready(sp)
        sp.say("Box now.")
        for n in (2, 3, 3):
            sp.helper.reply({"id": 1, "status": "error", "error": "cannot make it"})
            self.assertTrue(wait_until(lambda: len(self.said(sp.helper)) == n))
        self.assertTrue(wait_until(lambda: ("Box now.", "dropped", voice.UNSAYABLE) in self.events))
        self.assertEqual((sp.piper.state, sp._held, sp.lines, len(self.said(sp.helper))), ("ready", [], [], 3))

    def test_a_line_that_stops_the_helper_is_not_tried_for_ever(self):
        helpers = [FakeHelper() for _ in range(10)]
        sp = self.speaker(*helpers)
        self.ready(sp)
        sp.say("Box now.", stale_s=60.0)
        for _ in range(50):
            h = sp.helper
            if sp.piper.state == "ready" and sp.piper._pending:
                h.reply({"id": 1, "status": "playing", "audio_s": 2.0})
                h.die()
                self.assertTrue(wait_until(lambda: sp.piper.state == "failed" and (sp._held or not sp.piper._pending)))
            self.after(sp, 1.0)
            if sp.piper.state == "starting":
                self.is_ready(sp)
                time.sleep(0.05)
        self.assertEqual(sum(len(self.said(h)) for h in helpers), voice.TRIES)
        self.assertIn(("Box now.", "dropped", voice.UNSAYABLE), self.events)

    def test_an_info_call_is_left_with_the_app_while_the_voice_is_down(self):
        sp = self.speaker(FakeHelper())
        self.assertTrue(sp.free())
        sp.warm()
        self.assertFalse(sp.free())
        self.is_ready(sp)
        self.assertTrue(sp.free())
        sp.helper.die()
        self.assertTrue(wait_until(lambda: not sp.free()))
        sp.on = False                                              # nothing to be said: nothing held up
        self.assertTrue(sp.free())

    def test_a_line_of_the_last_session_is_not_said_after_a_restart(self):
        second = FakeHelper()
        sp = self.speaker(FakeHelper(), second)
        self.ready(sp)
        sp.say("Box now.")
        self.taken(sp, 1)
        sp.clear()                                                 # a stuck helper never drops it itself
        sp.helper.die()
        self.assertTrue(wait_until(lambda: ("Box now.", "dropped", "session over") in self.events))
        self.after(sp, 0.5)
        self.is_ready(sp)
        self.assertEqual((sp._held, self.said(second)), ([], []))

    def test_switched_off_the_lines_waiting_are_dropped_but_not_the_voice_test(self):
        sp = self.speaker(FakeHelper())
        sp.warm()
        sp.say("Box now.")
        sp.on = False
        sp.say("Race engineer voice check. Box this lap.", even_if_off=True)
        self.is_ready(sp)
        self.assertTrue(wait_until(lambda: self.said(sp.helper)))
        self.assertEqual(self.said(sp.helper), ["Race engineer voice check. Box this lap."])
        self.assertIn(("Box now.", "dropped", "voice off"), self.events)

    def test_a_new_speaker_says_every_line_not_being_said_yet(self):
        sp = self.speaker(FakeHelper())
        sp.warm()
        sp.say("Box in 3 laps.")                                   # kept while it loads, as p254
        sp.configure(speaker="p228")
        self.is_ready(sp)
        self.assertTrue(wait_until(lambda: self.said(sp.helper)))
        self.assertEqual(sp.helper.sent[-1]["speaker"], "p228")
        first = sp.helper.sent[-1]["id"]
        sp.helper.reply({"id": first, "status": "queued"})
        sp.helper.reply({"id": first, "status": "playing", "audio_s": 2.0})
        sp.say("Box next lap.")                                    # waiting in the helper, as p228
        old = sp.helper.sent[-1]["id"]
        sp.configure(speaker="p254")
        self.assertEqual([m for m in sp.helper.sent if "clear" in m], [{"clear": voice.CHANGED}])
        sp.helper.reply({"id": old, "status": "dropped", "why": voice.CHANGED})
        self.assertTrue(wait_until(lambda: "say" in sp.helper.sent[-1]))
        self.assertEqual((sp.helper.sent[-1]["say"], sp.helper.sent[-1]["speaker"]), ("Box next lap.", "p254"))
        self.assertEqual(sorted(sp.piper._pending), [first, old])      # the one being said is left alone
        self.assertNotIn(("Box next lap.", "dropped", voice.CHANGED), self.events)

    def test_a_new_speaker_after_a_restart_still_takes_the_lines_waiting(self):
        second = FakeHelper()
        sp = self.speaker(FakeHelper(), second)
        self.ready(sp)
        sp.say("Box now.")
        self.taken(sp, 1)
        sp.helper.die()                                            # the line is lost, and kept
        self.assertTrue(wait_until(lambda: sp.piper.state == "failed" and sp._held))
        self.after(sp, 0.5)
        self.is_ready(sp)
        self.assertTrue(wait_until(lambda: self.said(second) == ["Box now."]))
        sp.configure(speaker="p228")
        second.reply({"id": 1, "status": "dropped", "why": voice.CHANGED})
        self.assertTrue(wait_until(lambda: len(self.said(second)) == 2))
        self.assertEqual([m["speaker"] for m in second.sent if "say" in m], ["p254", "p228"])

    def test_switched_to_windows_a_line_given_back_late_never_takes_the_place_of_a_newer_one(self):
        clock, helper = self.clock, FakeHelper()
        win = TimedWindows(clock)
        sp = Speaker(on=True, engine="piper", windows=win, clock=clock,
                     piper=PiperVoice(["fake"], popen=lambda *a, **k: helper, clock=clock, timers=False))
        self.addCleanup(sp.close)
        sp.warm()
        helper.reply({"ready": True})
        self.assertTrue(wait_until(lambda: sp.piper.state == "ready"))
        sp.say("Old call.", stale_s=30.0, tag="bernie")            # the helper is stuck: no answer
        sp.configure(engine="windows")
        sp.say("New call.", stale_s=30.0, tag="bernie")
        clock.t += 6.0
        sp.piper.check()                                           # given up on
        self.assertTrue(wait_until(lambda: bool(win.started)))
        clock.t += 5.0
        time.sleep(0.3)
        self.assertEqual(win.started, ["New call."])

    def test_a_helper_that_no_longer_reads_is_stopped_and_never_holds_up_the_app(self):
        # A real process and a real pipe: it says it is ready and then never reads its input.
        def popen(*a, **k):
            return subprocess.Popen([sys.executable, "-c", "import time; print('{\"ready\": true}', flush=True); "
                                                           "time.sleep(60)"], **k)
        piper = PiperVoice(["fake"], popen=popen)
        self.addCleanup(piper.close)
        lost = []
        piper.on_lost = lambda line, why: lost.append(line.text)
        piper.start()
        self.assertTrue(wait_until(lambda: piper.state == "ready", 10.0))
        first = piper._proc
        self.assertTrue(piper.send(Line("Box this lap.", True, piper.clock(), 1, "p254", 0.85,
                                        until={"lap": 9, "frac": 0.5})))
        done = threading.Event()

        def updates():
            for n in range(400):                                   # more than the pipe holds
                piper.set_moment({"lap": 5, "frac": n / 1000, "in_pit": False})
            done.set()
        threading.Thread(target=updates, daemon=True).start()
        self.assertTrue(done.wait(12.0))
        self.assertTrue(wait_until(lambda: lost == ["Box this lap."], 5.0))
        self.assertIsNotNone(first.wait(5.0))

    def test_after_close_nothing_is_said_or_started(self):
        sp = self.speaker(FakeHelper(), FakeHelper())
        self.ready(sp)
        sp.close()
        self.assertFalse(sp.say("Box now."))
        self.assertEqual(sp.popens, 1)

    def test_a_long_line_made_ahead_is_known_to_be_playing_and_never_cut_off(self):
        # Its "playing" says "cached": true. That was read as a count of lines made ahead, so the line
        # looked stuck while it was being said.
        sp = self.speaker(FakeHelper(), FakeHelper())
        self.ready(sp)
        sp.say("Warm up slowly.", urgent=False)
        sp.helper.reply({"id": 1, "status": "queued"})
        sp.helper.reply({"id": 1, "status": "playing", "audio_s": 20.0, "cached": True})
        self.assertTrue(wait_until(lambda: ("Warm up slowly.", "playing", None) in self.events))
        for _ in range(4):
            self.after(sp, 5.0)
        self.assertEqual((sp.piper.state, sp.popens), ("ready", 1))
        sp.helper.reply({"id": 1, "status": "done"})
        self.assertTrue(wait_until(lambda: ("Warm up slowly.", "done", None) in self.events))
        sp.helper.reply({"cached": 12})
        self.assertTrue(wait_until(lambda: sp.piper.cached == 12))

    def test_a_said_line_is_not_said_again(self):
        first, second = FakeHelper(), FakeHelper()
        sp = self.speaker(first, second)
        self.ready(sp)
        sp.say("Box now.")
        for status in ("queued", "playing", "done"):
            first.reply({"id": 1, "status": status})
        self.assertTrue(wait_until(lambda: not sp.piper._pending))
        first.die()
        self.assertTrue(wait_until(lambda: sp.piper.state == "failed"))
        self.after(sp, 0.5)
        self.is_ready(sp)
        self.assertEqual((self.said(second), sp.lines), ([], []))

    def test_a_broken_pipe_keeps_the_line(self):
        first, second = FakeHelper(), FakeHelper()
        sp = self.speaker(first, second)
        self.ready(sp)
        first.broken = True
        sp.say("Box now.")
        self.assertEqual((sp.piper.state, [h.text for h in sp._held], sp.lines), ("failed", ["Box now."], []))
        self.assertIn("stopped", sp.status()["waiting"])
        self.after(sp, 0.5)
        self.is_ready(sp)
        self.assertTrue(wait_until(lambda: self.said(second) == ["Box now."]))

    def test_a_helper_that_keeps_stopping_is_tried_less_often(self):
        sp = self.speaker(*[OSError("no such file") for _ in range(20)])
        sp.say("Box this lap.")
        self.assertEqual((sp.popens, sp.piper.state, sp.lines), (1, "failed", []))
        self.assertIn("did not start", sp.status()["waiting"])
        started = [0]
        for t in range(1, 160):
            n = sp.popens
            self.after(sp, 1.0)
            if sp.popens > n:
                started.append(t)
        self.assertEqual(started, [0, 1, 6, 21, 81, 141])          # at once, then 5, 15, 60, 60 s
        sp._flush()                                                # (the watch's, every half second)
        self.assertEqual((sp._held, sp.lines), ([], []))           # over 30 s old: not said late

    def test_not_ready_in_thirty_seconds_it_is_started_again(self):
        first = FakeHelper()
        sp = self.speaker(first, FakeHelper())
        sp.warm()
        self.after(sp, 29.0)                                       # a PC busy loading the game
        self.assertEqual(sp.piper.state, "starting")
        self.after(sp, 1.5)
        self.assertTrue(first.killed)
        self.after(sp, 0.5)
        self.assertEqual((sp.popens, sp.piper.state), (2, "starting"))

    def test_the_windows_voice_is_used_when_chosen(self):
        sp = self.speaker(FakeHelper(), engine="windows")
        sp.say("Box now.")
        self.after(sp, 60.0)
        self.assertEqual(sp.popens, 0)                             # the helper is never started
        self.assertEqual((len(sp.lines), sp.status()["waiting"]), (1, None))

    def test_windows_chosen_while_lines_wait_says_them_and_leaves_the_helper_alone(self):
        sp = self.speaker(FakeHelper(), FakeHelper())
        self.ready(sp)
        sp.helper.die()
        self.assertTrue(wait_until(lambda: sp.piper.state == "failed"))
        sp.say("Box now.")
        self.assertEqual(sp.lines, [])
        sp.configure(engine="windows")
        self.assertEqual([l.text for l in sp.lines], ["Box now."])
        self.after(sp, 120.0)
        self.assertEqual(sp.popens, 1)

    def test_closed_it_is_not_started_again(self):
        sp = self.speaker(FakeHelper(), FakeHelper())
        self.ready(sp)
        sp.helper.die()
        self.assertTrue(wait_until(lambda: sp.piper.state == "failed"))
        sp.close()
        self.after(sp, 120.0)
        self.assertEqual((sp.popens, sp.piper.state), (1, "off"))

    def test_closed_while_it_is_being_started_no_helper_is_left(self):
        late = FakeHelper()
        piper = PiperVoice(["fake-helper"], popen=lambda *a, **k: (piper.close(), late)[1], clock=self.clock, timers=False)
        self.assertFalse(piper.start())
        self.assertEqual((late.killed, piper.state), (True, "off"))

    def test_a_long_line_being_said_is_given_its_time(self):
        sp = self.speaker(FakeHelper())
        self.ready(sp)
        sp.say("Box this lap. Driver change. Energy to 100 percent. Fuel, 64 litres. New tyres.")
        sp.say("Gap ahead 2.4 seconds.", urgent=False, stale_s=60.0)
        for msg in ({"id": 1, "status": "queued"}, {"id": 2, "status": "queued"},
                    {"id": 1, "status": "playing", "audio_s": 8.0}):
            sp.helper.reply(msg)
        self.assertTrue(wait_until(lambda: sp.piper._busy_until > self.clock.t))
        self.after(sp, 15.0)                                       # 8 s of speech, and a margin
        self.assertEqual(sp.piper.state, "ready")
        sp.helper.reply({"id": 1, "status": "done"})              # said; the gap line is next
        self.assertTrue(wait_until(lambda: 1 not in sp.piper._pending))
        self.after(sp, 11.0)
        self.assertEqual(sp.piper.state, "ready")
        self.after(sp, 2.0)                                        # but the gap line never starts
        self.assertEqual(sp.piper.state, "failed")
        self.assertEqual([h.id for h in sp._held], [2])

    def test_the_watch_brings_it_back_by_itself(self):
        helpers = [FakeHelper(), FakeHelper()]
        made = []

        def popen(*a, **k):
            made.append(helpers.pop(0))
            return made[-1]
        piper = PiperVoice(["fake-helper"], popen=popen, clock=self.clock)
        piper.WATCH_EVERY_S = 0.02
        win = FakeWindows()
        sp = Speaker(on=True, engine="piper", windows=win, piper=piper, clock=self.clock)
        self.addCleanup(sp.close)
        sp.warm()
        made[0].reply({"ready": True})
        self.assertTrue(wait_until(lambda: piper.state == "ready"))
        sp.say("Box now.")
        made[0].reply({"id": 1, "status": "queued"})
        self.assertTrue(wait_until(lambda: piper._pending and piper._pending[1]["acked"]))
        self.clock.t += 9.0                                        # stuck
        self.assertTrue(wait_until(lambda: len(made) == 2))
        made[1].reply({"ready": True})
        self.assertTrue(wait_until(lambda: self.said(made[1]) == ["Box now."]))
        self.assertIsNone(sp._windows)                             # the Windows voice was never even made
        sp.close()
        self.assertTrue(wait_until(lambda: not piper._watching))


class TimedWindows:
    """The Windows voice's player, faked: 'says' a line for 1 s of the fake clock per word."""
    available = True

    def __init__(self, clock):
        self.clock, self.started, self.until = clock, [], 0.0

    def set_speed(self, speed):
        pass

    def prepare(self, line):
        return line

    def start(self, line):
        self.started.append(line.text)
        self.until = self.clock() + len(line.text.split())

    def busy(self):
        return self.clock() < self.until

    def stop(self):
        self.until = 0.0

    def close(self):
        pass


class OneVoiceAtATimeTests(unittest.TestCase):
    """The voice changed in the settings while a call is being said: the two never talk at once."""

    def setUp(self):
        self.clock = Clock()
        self.win = TimedWindows(self.clock)
        self.helper = FakeHelper()
        piper = PiperVoice(["fake-helper"], popen=lambda *a, **k: self.helper, clock=self.clock, timers=False)
        self.sp = Speaker(on=True, engine="windows", windows=self.win, piper=piper, clock=self.clock)
        self.addCleanup(self.sp.close)

    def to_piper(self):
        self.sp.configure(engine="piper")
        self.helper.reply({"ready": True})
        self.assertTrue(wait_until(lambda: self.sp.piper.state == "ready"))

    def test_from_windows_to_piper_the_next_line_waits_for_the_one_being_said(self):
        self.sp.say("Box in 3 laps.", urgent=True)
        self.assertTrue(wait_until(lambda: self.win.started == ["Box in three laps."]))
        self.to_piper()
        self.sp.say("Box next lap.", urgent=True)
        self.assertEqual([m for m in self.helper.sent if "say" in m], [])
        self.clock.t += 5.0
        self.assertTrue(wait_until(self.sp._windows.idle))
        self.sp.set_moment(None)                                   # the app's next update
        self.assertEqual([m["say"] for m in self.helper.sent if "say" in m], ["Box next lap."])
        self.assertEqual(self.win.started, ["Box in three laps."])

    def test_from_windows_to_piper_the_lines_waiting_are_pipers(self):
        for text in ("Box in 3 laps.", "Box next lap.", "Fuel ratio too low."):
            self.sp.say(text, urgent=True)
        self.assertTrue(wait_until(lambda: self.win.started == ["Box in three laps."]))
        self.to_piper()
        self.clock.t += 5.0
        self.assertTrue(wait_until(self.sp._windows.idle))
        self.sp.set_moment(None)
        self.assertEqual([m["say"] for m in self.helper.sent if "say" in m], ["Box next lap.", "Fuel ratio too low."])
        self.assertEqual(self.win.started, ["Box in three laps."])

    def test_from_piper_to_windows_the_next_line_waits_for_the_one_being_said(self):
        self.to_piper()
        self.sp.say("Box this lap.", urgent=True)
        for msg in ({"id": 1, "status": "queued"}, {"id": 1, "status": "playing", "audio_s": 3.0}):
            self.helper.reply(msg)
        self.sp.configure(engine="windows")
        self.sp.say("Fuel ratio too low. Set 0.95.", urgent=True)
        time.sleep(0.2)
        self.assertEqual(self.win.started, [])
        self.helper.reply({"id": 1, "status": "done"})
        self.assertTrue(wait_until(lambda: len(self.win.started) == 1))


# -- the helper's lines made ahead, with a player that makes no sound -----------------------------

class MadeAheadTests(unittest.TestCase):
    """voice_helper.serve(): the lines made ahead give way to a line to say."""

    class Player:
        def __init__(self):
            self.order, self.cached, self.playing = [], 0, False
            self.making, self.go = threading.Event(), threading.Event()

        def cache(self, text, speaker, speed):
            self.order.append(("ahead", text))
            self.making.set()
            self.go.wait(5)
            self.cached += 1
            return True

        def prepare(self, line):
            self.order.append(("say", line.text))
            return line

        def start(self, handle):
            self.playing = True

        def busy(self):
            return self.playing

        def stop(self):
            self.playing = False

        def close(self):
            pass

    def test_none_is_begun_while_a_line_is_to_be_said_or_being_said(self):
        from race_engineer import voice_helper
        player, lines, out = self.Player(), queue.Queue(), []
        t = threading.Thread(target=voice_helper.serve, args=(iter(lines.get, None), out.append, player),
                             daemon=True)
        t.start()
        who = {"speaker": "p228", "speed": 0.85}
        lines.put(json.dumps({"cache": ["One.", "Two.", "Three."], **who}))
        self.assertTrue(player.making.wait(5))                     # "One." is being made
        lines.put(json.dumps({"id": 1, "say": "Out lap.", "urgent": False, **who}))
        self.assertTrue(wait_until(lambda: ("say", "Out lap.") in player.order))
        player.go.set()
        self.assertTrue(wait_until(lambda: any(m.get("status") == "playing" for m in out)))
        time.sleep(0.3)
        self.assertEqual(player.order, [("ahead", "One."), ("say", "Out lap.")])
        player.playing = False                                     # said: the rest are made now
        self.assertTrue(wait_until(lambda: player.cached == 3))
        self.assertEqual(player.order[2:], [("ahead", "Two."), ("ahead", "Three.")])
        lines.put(None)
        t.join(5)


# -- the real helper, in dry-run ------------------------------------------------------------------

@unittest.skipUnless(PIPER, "the Piper voice is not set up (python tools/setup_voice.py)")
class HelperProtocolTests(unittest.TestCase):
    """voice_helper.py with the real voice, over pipes, in dry-run: WAV files, nothing played."""

    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="voice-dryrun-")
        self.env = dict(os.environ, **{voice.DRYRUN_ENV: self.out, voice.DRYRUN_ENV + "_TIMESCALE": "0.5"})

    def start(self):
        proc = subprocess.Popen(PIPER, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                env=self.env, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.addCleanup(self.stop, proc)
        msgs = queue.Queue()
        threading.Thread(target=lambda: [msgs.put(json.loads(l)) for l in proc.stdout if l.strip()],
                         daemon=True).start()
        return proc, msgs

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=30)
        for stream in (proc.stdin, proc.stdout):
            try:
                stream.close()
            except OSError:
                pass

    @staticmethod
    def until(msgs, pred, timeout=30.0):
        seen = []
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                m = msgs.get(timeout=0.1)
            except queue.Empty:
                continue
            seen.append(m)
            if pred(m):
                return m, seen
        raise AssertionError(f"not seen; got {seen}")

    @staticmethod
    def send(proc, obj):
        proc.stdin.write(json.dumps(obj) + "\n")
        proc.stdin.flush()

    def test_ready_then_interrupt_then_error_then_quit(self):
        proc, msgs = self.start()
        ready, _ = self.until(msgs, lambda m: m.get("ready"))
        self.assertTrue(ready["dry_run"])
        self.assertEqual(ready["threads"], 2)
        self.assertEqual(ready["engine"], "sherpa-onnx 1.13.8")     # build.ps1 checks this line too
        gap = spoken("Gap ahead 2.4 seconds. Gap behind 1.8 seconds. Fastest sector 2, 31.42.")
        self.send(proc, {"id": 1, "say": gap, "speaker": "p254", "speed": 0.85, "urgent": False})
        playing, _ = self.until(msgs, lambda m: m.get("id") == 1 and m.get("status") == "playing")
        self.assertGreater(playing["audio_s"], 3.0)
        box = spoken("Box this lap. Energy to 85 percent. Fuel ratio 0.95. Keep these tyres. Rejoin P14.")
        self.send(proc, {"id": 2, "say": box, "speaker": "p254", "speed": 0.85, "urgent": True})
        self.send(proc, {"id": 3, "say": "Fastest sector three.", "speaker": "p254", "speed": 0.85, "urgent": False})
        _, seen = self.until(msgs, lambda m: m.get("id") == 2 and m.get("status") == "done")
        statuses = [(m.get("id"), m.get("status")) for m in seen]
        self.assertIn((1, "interrupted"), statuses)
        self.assertLess(statuses.index((1, "interrupted")), statuses.index((2, "playing")))
        self.until(msgs, lambda m: m.get("id") == 3 and m.get("status") == "done")    # after the urgent one
        self.send(proc, {"id": 4, "say": "Box now.", "speaker": "p999", "speed": 0.85, "urgent": True})
        err, _ = self.until(msgs, lambda m: m.get("id") == 4 and m.get("status") != "queued")
        self.assertEqual(err["status"], "error")
        self.assertIn("p999", err["error"])
        self.send(proc, {"id": 5, "say": "", "speaker": "p254", "speed": 0.85})
        self.assertEqual(self.until(msgs, lambda m: m.get("id") == 5)[0]["status"], "error")
        self.send(proc, {"quit": True})
        self.assertEqual(proc.wait(timeout=30), 0)
        wavs = sorted(p.name for p in Path(self.out).glob("*.wav"))
        self.assertEqual(wavs, ["0001-info-1.wav", "0002-urgent-2.wav", "0003-info-3.wav"])
        for name in wavs:
            with wave.open(str(Path(self.out) / name)) as w:
                self.assertEqual(w.getframerate(), 22050)
                self.assertGreater(w.getnframes() / 22050, 0.8)

    def test_every_call_renders_at_a_speaking_pace(self):
        # espeak-ng reads the worded calls as words: about 2 words a second on average at speed 0.85
        # (a hyphenated number counts as one word). Piper's sampling noise moves each line's length
        # from run to run (the slowest line measured 1.4 to 1.75), so each line gets a wide range and
        # the average a narrow one.
        lines = [spoken(voice.plain(l)) for l in WordingTests().every_call()][::3]
        self.env[voice.DRYRUN_ENV + "_TIMESCALE"] = "0.01"
        proc, msgs = self.start()
        self.until(msgs, lambda m: m.get("ready"))
        for i, text in enumerate(lines, 1):
            self.send(proc, {"id": i, "say": text, "speaker": "p228", "speed": 0.85, "urgent": True})
        proc.stdin.close()
        self.assertEqual(proc.wait(timeout=120), 0)
        rates = []
        for i, text in enumerate(lines, 1):
            path = next(Path(self.out).glob(f"*-urgent-{i}.wav"))
            with wave.open(str(path)) as w:
                seconds = w.getnframes() / w.getframerate()
                samples = array.array("h", w.readframes(w.getnframes()))
            rate = len(text.split()) / seconds
            rates.append(rate)
            self.assertTrue(1.0 < rate < 4.5, f"{text!r}: {rate:.1f} words a second")
            self.assertGreater(max(abs(x) for x in samples), 3000, text)   # not silence
        mean = sum(rates) / len(rates)
        self.assertTrue(1.7 < mean < 3.0, f"{mean:.2f} words a second on average")

    def test_the_speaker_with_the_real_helper(self):
        env = self.env

        def popen(*a, **k):
            return subprocess.Popen(*a, env=env, **k)

        sp = QuietSpeaker()
        sp.piper = PiperVoice(PIPER, popen=popen)
        sp.piper.on_lost, sp.piper.on_tick = sp._lost, sp._flush
        sp.set_engine("piper")
        self.addCleanup(sp.close)
        sp.warm()
        helper = sp.piper._proc
        self.addCleanup(lambda: (sp.close(), helper.wait(timeout=30), helper.stdout.close(), helper.stderr.close()))
        self.assertTrue(wait_until(lambda: sp.piper.state == "ready", 15))
        sp.say("Fuel ratio too low. Set 0.95.")
        self.assertTrue(wait_until(lambda: list(Path(self.out).glob("*-urgent-1.wav")), 15))
        events = []
        sp.on_event = lambda line, status, info: events.append((status, info.get("why")))
        sp.configure(speaker="p999")                               # not in the voice: dropped, and never Windows
        sp.say("Box now.")
        self.assertTrue(wait_until(lambda: ("dropped", voice.UNSAYABLE) in events, 15))
        self.assertEqual((sp.lines, sp.piper.state), ([], "ready"))

    def test_the_real_helper_killed_in_a_call_comes_back_and_says_it(self):
        procs = []

        def popen(*a, **k):
            procs.append(subprocess.Popen(*a, env=self.env, **k))
            return procs[-1]

        win = FakeWindows()
        sp = Speaker(on=True, engine="piper", speaker="p228", windows=win, piper=PiperVoice(PIPER, popen=popen))
        self.addCleanup(lambda: (sp.close(), [(p.wait(timeout=30), p.stdout.close(), p.stderr.close()) for p in procs]))
        events = []
        sp.on_event = lambda line, status, info: events.append((line.text, status, info.get("voice")))
        sp.say("Box this lap. Fuel, 64 litres. New tyres.")        # before it is even loaded
        text = "Box this lap. Fuel, sixty-four litres. New tyres."
        self.assertTrue(wait_until(lambda: (text, "playing", "piper") in events, 30))
        procs[0].kill()                                            # part way through the call
        self.assertTrue(wait_until(lambda: (text, "done", "piper") in events, 30))
        self.assertEqual(len(procs), 2)
        self.assertEqual({v for _, _, v in events}, {"piper"})
        self.assertIsNone(sp._windows)


VENV_PY = ROOT / ".venv-voice" / "Scripts" / "python.exe"
VOICE_DIR = ROOT / "voices" / voice.VOICE_NAME
CONVERT_CHECK = r"""
import json, random, sys
import numpy as np
import onnx
from onnx.reference import ReferenceEvaluator
sys.path.insert(0, sys.argv[1])
import voice_convert as vc
cfg = vc.load_config(sys.argv[2])
triples = vc.cluster_triples(cfg)
ev = ReferenceEvaluator(vc.merge_model(triples, cfg["phoneme_id_map"]["_"][0]))
singles = [k for k in cfg["phoneme_id_map"] if len(k) == 1 and k not in "_^$\n"]
halves = sorted({p for c in cfg["vowel_clusters"] for p in c})
rng = random.Random(7)
for _ in range(500):
    ph = [rng.choice(halves if rng.random() < 0.6 else singles) for _ in range(rng.randint(0, 12))]
    x = np.array([vc.sherpa_ids(cfg, ph)], np.int64)
    y, n = ev.run(None, {"input": x, "input_lengths": np.array([x.shape[1]], np.int64)})
    want = vc.reference_ids(cfg, ph)
    assert y.tolist() == [want] and n.tolist() == [len(want)], (ph, y, want)
m = onnx.load(sys.argv[3], load_external_data=False)
print(json.dumps({"triples": triples, "inputs": [i.name for i in m.graph.input],
                  "meta": {p.key: p.value for p in m.metadata_props}}))
"""


@unittest.skipUnless(VENV_PY.is_file() and voice.voice_files_ok(VOICE_DIR),
                     "the Piper voice is not set up (python tools/setup_voice.py)")
class VoiceConvertTests(unittest.TestCase):
    """tools/voice_convert.py, in the voice's own Python (it needs onnx; the app never does)."""

    def test_the_vowel_cluster_merge_matches_piper_and_the_metadata_is_sherpas(self):
        out = subprocess.run([str(VENV_PY), "-I", "-c", CONVERT_CHECK, str(ROOT / "tools"),
                              str(VOICE_DIR / f"{voice.VOICE_NAME}.onnx.json"), str(VOICE_DIR / f"{voice.VOICE_NAME}.onnx")],
                             capture_output=True, text=True, timeout=300,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        info = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertEqual(len(info["triples"]), 5)                     # aɪ aʊ eɪ oʊ ɔɪ
        self.assertEqual(info["inputs"], ["input", "input_lengths", "scales", "sid"])
        meta = info["meta"]
        self.assertEqual((meta["model_type"], meta["comment"], meta["voice"], meta["has_espeak"], meta["n_speakers"],
                          meta["sample_rate"]), ("vits", "piper", "en-gb-x-rp", "1", "109", "22050"))

    def test_the_tokens_are_single_symbols(self):
        lines = (VOICE_DIR / "tokens.txt").read_text(encoding="utf-8").split("\n")[:-1]
        self.assertGreater(len(lines), 150)
        for line in lines:
            sym, _, num = line.rpartition(" ")
            self.assertEqual(len(sym), 1, line)
            self.assertTrue(num.isdigit(), line)
        self.assertIn("Requires Piper 1.5", (VOICE_DIR / "MODEL_CARD").read_text(encoding="utf-8"))


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WindowsVoiceDryRunTests(unittest.TestCase):
    def test_the_windows_voice_writes_wav_files_in_dry_run(self):
        out = tempfile.mkdtemp(prefix="windows-dryrun-")
        env = dict(os.environ, **{voice.DRYRUN_ENV: out})
        player = voice.WindowsPlayer(popen=lambda *a, **k: subprocess.Popen(*a, env=env, **k))
        self.addCleanup(player.close)
        events = []
        ann = Announcer(player, on_event=lambda line, status, info: events.append((line.id, status)))
        self.addCleanup(ann.close)
        ann.add(Line(spoken("Box this lap. Rejoin P14."), True, time.monotonic(), 7))
        self.assertTrue(wait_until(lambda: (7, "done") in events, 30))
        self.assertTrue((Path(out) / "windows-7.wav").stat().st_size > 10000)


# -- options, the saved choice, the API and the page ----------------------------------------------

class OptionTests(unittest.TestCase):
    def setUp(self):
        import run
        self.run = run
        self.home = Path(tempfile.mkdtemp(prefix="voice-home-"))
        self.old = (run.HOME, run.find_piper)
        self.addCleanup(self.restore)
        run.HOME = self.home
        run.find_piper = lambda home, packaged: (["helper", "--voice-dir", str(self.home / "nope")], "")

    def restore(self):
        self.run.HOME, self.run.find_piper = self.old

    def choose(self, *argv):
        ap = argparse.ArgumentParser()
        ap.add_argument("--voice-engine", choices=["auto", "piper", "windows"])
        ap.add_argument("--voice-speaker")
        ap.add_argument("--voice-speed", type=float)
        with contextlib.redirect_stderr(io.StringIO()):
            return self.run.voice_choice(ap.parse_args(argv), ap)

    def save(self, **v):
        (self.home / "settings.json").write_text(json.dumps({"voice": v}), encoding="utf-8")

    def test_defaults(self):
        c = self.choose()
        self.assertEqual((c["voice_engine"], c["voice_speaker"], c["voice_speed"]), ("auto", "p254", 0.85))
        self.assertEqual(c["settings_path"], self.home / "settings.json")

    def test_the_saved_choice_is_used(self):
        self.save(engine="piper", speaker="p228", speed=0.75)
        c = self.choose()
        self.assertEqual((c["voice_engine"], c["voice_speaker"], c["voice_speed"]), ("piper", "p228", 0.75))

    def test_the_command_line_wins(self):
        self.save(engine="piper", speaker="p228", speed=0.75)
        c = self.choose("--voice-engine", "windows", "--voice-speed", "1", "--voice-speaker", "p232")
        self.assertEqual((c["voice_engine"], c["voice_speaker"], c["voice_speed"]), ("windows", "p232", 1.0))
        c = self.choose("--voice-speed", "1.2")                    # only what is given wins
        self.assertEqual((c["voice_engine"], c["voice_speaker"], c["voice_speed"]), ("piper", "p228", 1.2))

    def test_bad_values(self):
        for argv in (["--voice-speed", "0.5"], ["--voice-speed", "1.4"], ["--voice-speaker", "254"],
                     ["--voice-speaker", "Test Driver"]):
            with self.assertRaises(SystemExit):
                self.choose(*argv)
        self.save(engine="loud", speaker="x", speed=9)             # a broken file is ignored
        c = self.choose()
        self.assertEqual((c["voice_engine"], c["voice_speaker"], c["voice_speed"]), ("auto", "p254", 0.85))
        (self.home / "settings.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self.choose()["voice_engine"], "auto")

    def test_piper_chosen_but_not_installed(self):
        self.run.find_piper = lambda home, packaged: (None, "the Piper voice is not set up")
        self.save(engine="piper")
        self.assertEqual(self.choose()["voice_engine"], "piper")     # as set: never the Windows voice instead
        with self.assertRaises(SystemExit):
            self.choose("--voice-engine", "piper")

    def test_the_options_reach_the_app(self):
        seen = {}

        class FakeApp:
            def __init__(self, make_source, **kw):
                seen.update(kw)

        class Out(io.StringIO):
            def reconfigure(self, **kw):
                pass

        self.save(speaker="p226", speed=0.75)
        old = (self.run.App, self.run.serve, sys.argv)
        self.run.App, self.run.serve = FakeApp, lambda *a, **k: None
        try:
            sys.argv = ["run.py", "--source", "sim", "--no-claude", "--voice", "off", "--voice-speed", "1"]
            with contextlib.redirect_stdout(Out()):
                self.run.main()
        finally:
            self.run.App, self.run.serve, sys.argv = old
        self.assertEqual((seen["voice_speaker"], seen["voice_speed"]), ("p226", 1.0))


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.settings = Path(tempfile.mkdtemp(prefix="voice-api-")) / "settings.json"
        self.app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False,
                       settings_path=self.settings)
        self.app.speaker = Recorder(Clock(), [FakeHelper(), FakeHelper()], engine="windows")

    def test_valid_choices_are_applied_and_saved(self):
        status, reply = self.app.set_voice({"engine": "piper", "speaker": "p228", "speed": 0.75})
        self.assertEqual(status, 200)
        self.assertEqual((reply["engine"], reply["speaker"], reply["speed"]), ("piper", "p228", 0.75))
        self.assertEqual(self.app.speaker.popens, 1)              # the voice is loaded at once
        self.assertEqual(json.loads(self.settings.read_text())["voice"],
                         {"engine": "piper", "speaker": "p228", "speed": 0.75})
        status, reply = self.app.set_voice({"engine": "windows", "speed": 1})
        self.assertEqual((status, reply["engine"], reply["speed"]), (200, "windows", 1.0))
        self.assertEqual(voice.saved_voice(self.settings), {"engine": "windows", "speaker": "p228", "speed": 1.0})

    def test_bad_values_are_refused_and_change_nothing(self):
        before = self.app.speaker.status()
        for body in ({"engine": "kokoro"}, {"engine": "PIPER"}, {"speaker": "p999"}, {"speaker": 254},
                     {"speed": 2}, {"speed": "0.85"}, {"speed": True}, {"on": "yes"}, {"test": "please"},
                     {"volume": 5}, {}, [], None, {"engine": "piper", "speed": 0.1},
                     # the wrong kind of value, null included, is refused too (not a crash, not a 200)
                     {"speaker": ["p254"]}, {"speaker": {"a": 1}}, {"engine": ["piper"]}, {"engine": {"x": 1}},
                     {"engine": None}, {"speaker": None}, {"speed": None}, {"on": None}, {"test": None},
                     {"speed": float("nan")}, {"speed": float("inf")}, {"speed": [0.85]},
                     {"engine": "windows", "speaker": None}):
            status, reply = self.app.set_voice(body)
            self.assertEqual(status, 400, body)
            self.assertIn("error", reply)
        self.assertEqual(self.app.speaker.status(), before)
        self.assertFalse(self.settings.exists())

    def test_only_what_the_page_chose_is_saved(self):
        # The engine here came from the command line (--voice-engine windows), not from the page:
        # changing only the speed on the page must not pin later starts to the Windows voice.
        self.settings.write_text(json.dumps({"voice": {"engine": "piper", "speaker": "p228"}, "other": 1}),
                                 encoding="utf-8")
        status, reply = self.app.set_voice({"speed": 1.0})
        self.assertEqual((status, reply["engine"]), (200, "windows"))
        saved = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertEqual(saved["voice"], {"engine": "piper", "speaker": "p228", "speed": 1.0})
        self.assertEqual(saved["other"], 1)
        fresh = Path(tempfile.mkdtemp(prefix="voice-api-")) / "settings.json"
        self.app.settings_path = fresh
        self.app.set_voice({"speaker": "p232"})
        self.assertEqual(json.loads(fresh.read_text(encoding="utf-8"))["voice"], {"speaker": "p232"})

    def test_piper_is_refused_when_not_installed(self):
        self.app.speaker = QuietSpeaker()
        status, reply = self.app.set_voice({"engine": "piper"})
        self.assertEqual(status, 400)
        self.assertIn("not available", reply["error"])

    def test_on_off_and_test_still_work(self):
        self.assertEqual(self.app.set_voice({"on": False})[1]["on"], False)
        status, reply = self.app.set_voice({"test": True})
        self.assertEqual(status, 200)
        self.assertEqual(self.app.speaker.lines[-1].text, "Race engineer voice check. Box this lap.")
        self.assertTrue(self.app.speaker.lines[-1].urgent)
        for key in ("engine", "speaker", "speed", "engines", "helper", "waiting"):
            self.assertIn(key, reply)

    def test_the_state_reports_the_voice(self):
        sim = Simulator(race_minutes=30, seed=3)

        class Source:
            n = 0

            def poll(self):
                self.n += 1
                if self.n > 2:
                    raise _End
                sim.step(2.0)
                return sim.snapshot()

            def track_outline(self):
                return sim.track_outline()

        app = App(Source, log_dir=None, use_claude=False, hz=1000.0)
        app.speaker = QuietSpeaker(on=False)
        with self.assertRaises(_End):
            app.run_forever()
        v = json.loads(app.state_json)["voice"]
        self.assertEqual((v["engine"], v["speaker"], v["speed"], v["engines"], v["helper"]),
                         ("windows", "p254", 0.85, ["windows"], "missing"))


class PageTests(unittest.TestCase):
    def test_the_setup_page_has_the_voice_and_speed_pickers(self):
        page = (ROOT / "race_engineer" / "web" / "setup.html").read_text(encoding="utf-8")
        for text in ('id="v-voice"', 'id="v-speed"', 'id="v-test"', 'id="v-traffic"', "/api/voice",
                     "Piper p254 · Surrey male", "Piper p226 · Surrey male", "Piper p232 · Southern English male",
                     "Piper p228 · Southern English female", "Windows voice", "0.75", "0.85", "1.0",
                     "The calls wait for this voice", "postVoice({ test: true })"):
            self.assertIn(text, page)

    def test_the_main_page_has_no_voice_panel(self):
        # The voice is set up in the start window (and on /setup), not on the Main screen.
        page = (ROOT / "race_engineer" / "web" / "index.html").read_text(encoding="utf-8")
        for text in ('id="voice-panel"', "v-voice", "v-speed", "v-test", "v-traffic", "/api/voice", "drawVoice"):
            self.assertNotIn(text, page)

    def test_the_pit_screen_gets_nothing_new(self):
        page = (ROOT / "race_engineer" / "web" / "pit.html").read_text(encoding="utf-8")
        for text in ("v-voice", "v-speed", "engine:", "speaker:", "Piper"):
            self.assertNotIn(text, page)


class StandardLibraryOnlyTests(unittest.TestCase):
    """The race engineer itself imports nothing outside the standard library. The Piper helper is
    run as its own process and is the only module that loads the speech engine."""
    ALLOWED = {"strategist.py": {"anthropic"},           # the optional Claude link, never in the tester build
               "voice_helper.py": {"sherpa_onnx"}}

    def test_imports(self):
        for path in sorted((ROOT / "race_engineer").glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [node.module]
                else:
                    continue
                for name in names:
                    top = name.split(".")[0]
                    if top in ("race_engineer", "__future__") or top in sys.stdlib_module_names:
                        self.assertNotEqual(name, "race_engineer.voice_helper", path.name)
                        continue
                    self.assertIn(top, self.ALLOWED.get(path.name, set()), f"{path.name} imports {name}")
            if path.name != "voice_helper.py":
                self.assertNotIn("voice_helper", {getattr(n, "module", None) for n in ast.walk(tree)}, path.name)

    def test_run_py_too(self):
        tree = ast.parse((ROOT / "run.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                top = node.module.split(".")[0]
                self.assertTrue(top in sys.stdlib_module_names or top in ("race_engineer", "__future__"), node.module)


if __name__ == "__main__":
    unittest.main()
