"""Late and lost calls in the voice's queue (voice.py, voice_helper.py, pitcalls.py, traffic.py,
server.py): every line has a limit, a box call is never said after the pit entry it was for nor a
countdown line after its lap, a traffic warning held behind an urgent line is said after it if still
true, and a new session clears the queue. An urgent line is never cut off.

Nothing here makes a sound: the players are fakes.
"""
from __future__ import annotations

import json
import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from race_engineer import voice, voice_helper  # noqa: E402
from race_engineer.pitcalls import Call, PitCalls, box_until, call_until, car_moment, next_stop  # noqa: E402
from race_engineer.model import SourceNotReady  # noqa: E402
from race_engineer.server import App  # noqa: E402
from race_engineer.traffic import Traffic  # noqa: E402
from race_engineer.voice import (TRAFFIC, URGENT_STALE_S, Announcer, Line, PiperVoice, Speaker,  # noqa: E402
                                 clean_moment, clean_until, over)
from test_pitcalls import make_state  # noqa: E402
from test_traffic import car, snap  # noqa: E402
from test_voice import FakeHelper, Recorder, wait_until  # noqa: E402


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class FakePlayer:
    """Plays nothing: 'plays' a line for 1 s of the fake clock per word."""

    def __init__(self, clock):
        self.clock = clock
        self.started, self.stopped = [], 0
        self.until = 0.0
        self.on_prepare = None

    def prepare(self, line):
        if self.on_prepare is not None:
            self.on_prepare(line)
        return line

    def start(self, line):
        self.started.append(line.text)
        self.until = self.clock() + len(line.text.split())

    def busy(self):
        return self.clock() < self.until

    def stop(self):
        self.stopped += 1
        self.until = 0.0


READOUT = " ".join(["word"] * 20)            # Bernie's plan read out: 20 s of the fake player
BOX_UNTIL = {"at": 10.95, "track": True}     # "Box, box." on lap 10, the pit entry at 0.95


# -- the rules ---------------------------------------------------------------------------------------

class OverTests(unittest.TestCase):
    def test_what_makes_a_line_no_longer_true(self):
        on = {"lap": 10, "frac": 0.8, "in_pit": False}
        self.assertIsNone(over(BOX_UNTIL, on))
        self.assertEqual(over(BOX_UNTIL, dict(on, frac=0.95)), "past the pit entry")
        self.assertEqual(over(BOX_UNTIL, dict(on, frac=0.97, in_pit=True)), "the car is in the pit lane")
        self.assertEqual(over(BOX_UNTIL, {"lap": 11, "frac": 0.02, "in_pit": False}), "past the pit entry")
        countdown = {"lap": 9, "track": True}
        self.assertIsNone(over(countdown, {"lap": 9, "frac": 0.99, "in_pit": False}))
        self.assertEqual(over(countdown, {"lap": 10, "frac": 0.0, "in_pit": False}), "the lap it was for is over")
        # Nothing known: still true (only the time limit then).
        self.assertIsNone(over(None, on))
        self.assertIsNone(over(BOX_UNTIL, None))
        self.assertIsNone(over(BOX_UNTIL, {"in_pit": False}))
        self.assertIsNone(over({"track": True}, {"lap": 30, "frac": 0.5, "in_pit": False}))

    def test_only_valid_values_are_kept(self):
        self.assertIsNone(clean_until({"lap": True, "at": "x", "track": 1}))
        self.assertIsNone(clean_until("box"))
        self.assertEqual(clean_until({"lap": 9, "at": float("nan"), "track": True, "x": 1}), {"lap": 9, "track": True})
        self.assertEqual(clean_moment({"lap": 3, "frac": 1.5, "in_pit": "no"}), {"lap": 3})
        self.assertIsNone(clean_moment({"frac": -0.1}))
        self.assertEqual(clean_moment({"lap": 3, "frac": 0.25, "in_pit": True}), {"lap": 3, "frac": 0.25, "in_pit": True})

    def test_every_line_has_a_limit(self):
        ann = Announcer(FakePlayer(Clock()), clock=Clock(), thread=False)
        self.assertEqual(voice.line_limit(Line("Box this lap.", True, 0.0)), URGENT_STALE_S)
        self.assertEqual(voice.line_limit(Line("Gap ahead 2 seconds.", False, 0.0)), voice.STALE_S)
        self.assertEqual(voice.line_limit(Line("Hypercar, 1 second.", False, 0.0, priority=TRAFFIC, stale_s=0.8)), 0.8)
        self.assertEqual(URGENT_STALE_S, 30.0)


# -- the Windows voice's queue (the helper runs the same Announcer) ------------------------------------

class AnnouncerTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.player = FakePlayer(self.clock)
        self.events = []
        self.ann = Announcer(self.player, clock=self.clock, thread=False,
                             on_event=lambda line, status, info: self.events.append((line.text, status, info.get("why"))))

    def add(self, text, urgent=True, **kw):
        self.ann.add(Line(text, urgent, self.clock(), **kw))

    def run_for(self, seconds, step=0.25):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.ann.pump()
            self.clock.t += step
        self.ann.pump()

    def test_an_urgent_line_waiting_more_than_30_seconds_is_dropped(self):
        self.add(" ".join(["word"] * 40))                          # 40 s
        self.ann.pump()
        self.add("Box this lap.")
        self.run_for(45)
        self.assertEqual(len(self.player.started), 1)
        self.assertIn(("Box this lap.", "dropped", "stale"), self.events)
        self.assertEqual(self.player.stopped, 0)                    # the long one is never cut off

    def test_an_urgent_line_within_its_limit_is_said(self):
        self.add(READOUT)
        self.ann.pump()
        self.add("Box this lap.")
        self.run_for(25)
        self.assertEqual(self.player.started, [READOUT, "Box this lap."])

    def test_box_box_waiting_behind_the_readout_is_dropped_at_the_pit_entry(self):
        self.ann.set_moment({"lap": 10, "frac": 0.76, "in_pit": False})
        self.add(READOUT)
        self.ann.pump()
        self.add("Box, box. All New Mediums.", until=BOX_UNTIL)
        self.ann.set_moment({"lap": 10, "frac": 0.9, "in_pit": False})
        self.assertEqual(len(self.ann.queue), 1)                    # still true: it waits
        self.ann.set_moment({"lap": 10, "frac": 0.951, "in_pit": False})
        self.assertEqual(len(self.ann.queue), 0)
        self.assertIn(("Box, box. All New Mediums.", "dropped", "past the pit entry"), self.events)
        self.run_for(25)
        self.assertEqual(self.player.started, [READOUT])
        self.assertEqual(self.player.stopped, 0)                    # the readout is never cut off

    def test_in_the_pit_lane_and_after_the_lap(self):
        self.add(READOUT)
        self.ann.pump()
        self.add("Box this lap. Fuel, 62 litres.", until={"at": 10.95, "track": True})
        self.add("Box next lap. Fuel, 62 litres.", until={"lap": 9, "track": True})
        self.ann.set_moment({"lap": 10, "frac": 0.01, "in_pit": False})
        self.assertEqual([t for t, s, _ in self.events if s == "dropped"], ["Box next lap. Fuel, 62 litres."])
        self.ann.set_moment({"lap": 10, "frac": 0.94, "in_pit": True})
        self.assertIn(("Box this lap. Fuel, 62 litres.", "dropped", "the car is in the pit lane"), self.events)

    def test_a_line_still_true_is_said_after_the_urgent_one(self):
        self.ann.set_moment({"lap": 10, "frac": 0.76, "in_pit": False})
        self.add(" ".join(["word"] * 5))
        self.ann.pump()
        self.add("Box, box. All New Mediums.", until=BOX_UNTIL)
        self.ann.set_moment({"lap": 10, "frac": 0.8, "in_pit": False})
        self.run_for(10)
        self.assertEqual(self.player.started[-1], "Box, box. All New Mediums.")

    def test_checked_again_once_its_speech_is_made(self):
        # The car reaches the pit entry while the line's speech is being made: not started.
        self.ann.set_moment({"lap": 10, "frac": 0.94, "in_pit": False})
        self.player.on_prepare = lambda line: self.ann.set_moment({"lap": 10, "frac": 0.96, "in_pit": False})
        self.add("Box, box. All New Mediums.", until=BOX_UNTIL)
        self.run_for(2)
        self.assertEqual(self.player.started, [])
        self.assertIn(("Box, box. All New Mediums.", "dropped", "past the pit entry"), self.events)

    def test_checked_when_its_turn_comes(self):
        # The moment as last set is checked when the line's turn comes (the moment may come first).
        self.ann.moment = {"lap": 11, "frac": 0.1, "in_pit": False}
        self.add("Box next lap.", until={"lap": 10, "track": True})
        self.ann.pump()
        self.assertEqual(self.player.started, [])
        self.assertIn(("Box next lap.", "dropped", "the lap it was for is over"), self.events)

    def test_a_line_being_said_is_never_cut_off_for_its_moment(self):
        self.ann.set_moment({"lap": 10, "frac": 0.8, "in_pit": False})
        self.add("Box, box. All New Mediums.", until=BOX_UNTIL)
        self.ann.pump()
        self.ann.set_moment({"lap": 10, "frac": 0.97, "in_pit": True})
        self.assertEqual(self.player.stopped, 0)
        self.run_for(6)
        self.assertIn(("Box, box. All New Mediums.", "done", None), self.events)

    def test_clear_drops_the_waiting_lines_and_lets_the_one_being_said_finish(self):
        self.add(READOUT)
        self.ann.pump()
        self.add("Box this lap.")
        self.add("Hypercar, 3 seconds.", False, priority=TRAFFIC, stale_s=1.5)
        self.add("Gap ahead 2 seconds.", False)
        self.ann.clear("session over")
        self.assertEqual(self.player.stopped, 0)
        self.assertEqual(sorted(t for t, s, w in self.events if s == "dropped" and w == "session over"),
                         ["Box this lap.", "Gap ahead 2 seconds.", "Hypercar, 3 seconds."])
        self.run_for(25)
        self.assertEqual(self.player.started, [READOUT])
        self.assertIn((READOUT, "done", None), self.events)

    def test_clear_while_a_line_is_being_made(self):
        self.player.on_prepare = lambda line: self.ann.clear("session over")
        self.add("Box this lap.")
        self.run_for(2)
        self.assertEqual(self.player.started, [])
        self.assertIn(("Box this lap.", "dropped", "session over"), self.events)

    def test_urgent_busy(self):
        self.assertFalse(self.ann.urgent_busy())
        self.add("Gap ahead 2 seconds.", False)
        self.add("Hypercar, 3 seconds.", False, priority=TRAFFIC, stale_s=1.5)
        self.assertFalse(self.ann.urgent_busy())
        self.add("Box this lap.")
        self.assertTrue(self.ann.urgent_busy())                     # waiting
        self.run_for(1)
        self.assertTrue(self.ann.urgent_busy())                     # being said
        self.run_for(10)
        self.assertFalse(self.ann.urgent_busy())


# -- the Piper helper: what the app sends it ------------------------------------------------------------

class PiperProtocolTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.sp = Recorder(self.clock, [FakeHelper()], engine="piper")
        self.addCleanup(self.sp.close)
        self.sp.warm()
        self.sp.helper.reply({"ready": True, "load_s": 0.7})
        self.assertTrue(wait_until(lambda: self.sp.piper.state == "ready"))

    def test_the_moment_goes_before_a_line_that_needs_it_and_then_only_when_it_changes(self):
        sent = self.sp.helper.sent
        self.sp.set_moment({"lap": 10, "frac": 0.76, "in_pit": False})
        self.assertEqual(sent, [])                                  # no line needs it yet
        self.sp.say("Box, box. All New Mediums.", until=BOX_UNTIL)
        self.assertEqual(sent[0], {"moment": {"lap": 10, "frac": 0.76, "in_pit": False}})
        self.assertEqual(sent[1]["until"], BOX_UNTIL)
        self.sp.set_moment({"lap": 10, "frac": 0.76, "in_pit": False})
        self.assertEqual(len(sent), 2)                              # unchanged: not sent again
        self.sp.set_moment({"lap": 10, "frac": 0.8, "in_pit": False})
        self.assertEqual(sent[2], {"moment": {"lap": 10, "frac": 0.8, "in_pit": False}})
        # The line said: no more moments.
        self.sp.helper.reply({"id": sent[1]["id"], "status": "playing", "audio_s": 2.0})
        self.sp.helper.reply({"id": sent[1]["id"], "status": "done"})
        self.assertTrue(wait_until(lambda: not self.sp.piper.talking()))
        self.sp.set_moment({"lap": 10, "frac": 0.9, "in_pit": False})
        self.assertEqual(len(sent), 3)

    def test_a_line_with_no_moment_sends_none(self):
        self.sp.set_moment({"lap": 10, "frac": 0.5, "in_pit": False})
        self.sp.say("Gap ahead 2 seconds.", urgent=False)
        self.assertEqual([m for m in self.sp.helper.sent if "moment" in m], [])
        self.assertNotIn("until", self.sp.helper.sent[0])

    def test_clear_and_urgent_busy(self):
        self.assertFalse(self.sp.urgent_busy())
        self.sp.say("Box this lap.")
        self.assertTrue(self.sp.urgent_busy())
        self.sp.clear("session over")
        self.assertEqual(self.sp.helper.sent[-1], {"clear": "session over"})
        line_id = self.sp.helper.sent[0]["id"]
        self.sp.helper.reply({"id": line_id, "status": "dropped", "why": "session over"})
        self.assertTrue(wait_until(lambda: not self.sp.urgent_busy()))
        self.assertIsNone(self.sp.moment)


class TimedPlayer:
    """For the helper's serve(): 'plays' a line for 0.2 s a word of real time; nothing is heard."""

    def __init__(self):
        self.started, self.stopped, self.until = [], 0, 0.0

    def prepare(self, line):
        return {"line": line, "info": {}}

    def start(self, handle):
        self.started.append(handle["line"].text)
        self.until = time.monotonic() + 0.2 * len(handle["line"].text.split())

    def busy(self):
        return time.monotonic() < self.until

    def stop(self):
        self.stopped += 1
        self.until = 0.0


class HelperServeTests(unittest.TestCase):
    """voice_helper.serve() with a fake player: the same rules in the helper's own queue."""

    def serve(self, requests):
        out, player = [], TimedPlayer()
        lock = threading.Lock()

        def emit(obj):
            with lock:
                out.append(obj)

        def lines():
            for req in requests:
                if callable(req):
                    req(player)
                    continue
                yield json.dumps(req) + "\n"

        voice_helper.serve(lines(), emit, player)
        return out, player

    @staticmethod
    def line(i, text, **kw):
        return {"id": i, "say": text, "speaker": "p254", "speed": 0.85, "urgent": True, **kw}

    @staticmethod
    def started(n):
        def wait(player):
            assert wait_until(lambda: len(player.started) >= n), player.started
        return wait

    def test_a_box_call_past_its_pit_entry_is_dropped(self):
        out, player = self.serve([
            self.line(1, "one two three four five six seven eight"),
            self.started(1),
            {"moment": {"lap": 10, "frac": 0.8, "in_pit": False}},
            self.line(2, "Box, box. All New Mediums.", until=BOX_UNTIL),
            self.line(3, "Box next lap.", until={"lap": 9, "track": True}),
            {"moment": {"lap": 10, "frac": 0.96, "in_pit": False}},
        ])
        status = {(m.get("id"), m.get("status")): m for m in out if "status" in m}
        self.assertEqual(status[(2, "dropped")]["why"], "past the pit entry")
        self.assertEqual(status[(3, "dropped")]["why"], "the lap it was for is over")
        self.assertIn((1, "done"), status)
        self.assertEqual(player.started, ["one two three four five six seven eight"])
        self.assertEqual(player.stopped, 0)

    def test_clear_drops_what_waits_and_lets_the_line_being_said_finish(self):
        out, player = self.serve([
            self.line(1, "one two three four five"),
            self.started(1),
            self.line(2, "Box this lap."),
            {"clear": "session over"},
        ])
        status = {(m.get("id"), m.get("status")): m for m in out if "status" in m}
        self.assertEqual(status[(2, "dropped")]["why"], "session over")
        self.assertIn((1, "done"), status)
        self.assertNotIn((1, "interrupted"), status)
        self.assertEqual(player.started, ["one two three four five"])

    def test_bad_values_are_ignored(self):
        out, player = self.serve([
            {"moment": "nowhere"},
            self.line(1, "Box this lap.", until={"lap": "ten"}),
            {"clear": {"x": 1}},
        ])
        self.assertNotIn("error", {k for m in out for k in m})
        self.assertTrue(any(m.get("status") == "done" or m.get("why") == "session over" for m in out))


# -- the pit calls: what each one carries ------------------------------------------------------------------

class PitCallUntilTests(unittest.TestCase):
    def run_calls(self, calls, **kw):
        said, start = [], kw.pop("t", 100.0)
        entry = kw.pop("entry", None)
        for i in range(11):
            state = make_state(t=start + i * 0.5, **kw)
            if entry is not None:
                state["pit_times"] = {"entry_frac": entry}
                state["next_stop"] = next_stop(state)
            said += calls.update(state)
        return said

    def test_the_box_calls_are_true_until_the_pit_entry_and_the_countdown_for_its_lap(self):
        calls = PitCalls()
        (five,) = self.run_calls(calls, lap=5, t=50)
        self.assertEqual(five.until, {"lap": 5, "track": True})
        (nxt,) = self.run_calls(calls, lap=9, t=300)
        self.assertTrue(nxt.startswith("Box next lap."))
        self.assertEqual(nxt.until, {"lap": 9, "track": True})
        (box,) = self.run_calls(calls, lap=10, frac=0.1, t=400)
        self.assertTrue(box.startswith("Box this lap."))
        self.assertEqual(box.until, {"at": 10.95, "track": True})    # the pit entry assumed at 0.95
        (remind,) = self.run_calls(calls, lap=10, frac=0.8, t=450)
        self.assertEqual(remind, "Box, box. Box this lap.")
        self.assertEqual(remind.until, {"at": 10.95, "track": True})

    def test_a_pit_entry_just_after_the_line(self):
        calls = PitCalls()
        (box,) = self.run_calls(calls, lap=10, frac=0.1, t=400, entry=0.03)
        self.assertEqual(box.until, {"at": 11.03, "track": True})

    def test_the_kinds(self):
        self.assertEqual(call_until("puncture", 10, 0.2, 0.95), {"track": True})
        self.assertEqual(call_until("lost", 10, 0.2, 0.95), {"track": True})
        self.assertEqual(call_until("now", 10, 0.2, 0.95), {"at": 10.95, "track": True})
        self.assertEqual(call_until("cover_now", 10, 0.2, None), {"at": 11.0, "track": True})
        self.assertIsNone(call_until("gap", 10, 0.2, 0.95))
        self.assertIsNone(call_until("ratio", 10, 0.2, 0.95))
        self.assertEqual(box_until(10, 0.2, 1.7), {"at": 11.0, "track": True})   # not a share of the lap

    def test_the_cover_call_made_past_the_pit_entry_is_for_the_next_one(self):
        # Said once only: made after this lap's pit entry it is true until the next one, not dropped
        # at once. A box call for this lap made then is not (it is made again on the next lap).
        self.assertEqual(call_until("cover_now", 10, 0.97, 0.93), {"at": 11.93, "track": True})
        self.assertEqual(call_until("cover_now", 10, 0.5, 0.93), {"at": 10.93, "track": True})
        self.assertEqual(call_until("cover_now", 10, 0.97, 0.03), {"at": 11.03, "track": True})
        self.assertEqual(call_until("box", 10, 0.97, 0.93), {"at": 10.93, "track": True})
        self.assertEqual(call_until("now", 10, 0.97, 0.93), {"at": 10.93, "track": True})

    def test_a_plan_change_that_is_this_laps_box_call_is_true_until_the_pit_entry(self):
        def changed(state):
            state["baseline"] = {"n": 1, "status": "following", "next_lap": 10, "changed": {"n": 1}}
            return state

        calls, said = PitCalls(), []
        for i in range(11):
            said += calls.update(changed(make_state(lap=10, frac=0.1, t=400 + i * 0.5)))
        (plan,) = [c for c in said if c.startswith("Plan changed. Box lap 10.")]
        self.assertEqual(plan.until, {"at": 10.95, "track": True})
        # For a later lap it is not this lap's box call: only the voice's time limit.
        calls, said = PitCalls(), []
        for i in range(11):
            state = make_state(lap=4, frac=0.1, t=400 + i * 0.5)
            state["baseline"] = {"n": 1, "status": "following", "next_lap": 10, "changed": {"n": 1}}
            said += calls.update(state)
        (plan,) = [c for c in said if c.startswith("Plan changed.")]
        self.assertIsNone(plan.until)

    def test_the_car_moment(self):
        self.assertEqual(car_moment(make_state(lap=10, frac=0.8)), {"lap": 10, "frac": 0.8, "in_pit": False})
        self.assertEqual(car_moment(make_state(lap=10, frac=float("nan"), in_pit=True)), {"lap": 10, "in_pit": True})
        self.assertIsNone(car_moment({}))
        self.assertIsNone(car_moment(None))

    def test_box_box_held_behind_a_long_line_is_never_said_after_the_pit_entry(self):
        clock = Clock()
        player = FakePlayer(clock)
        events = []
        ann = Announcer(player, clock=clock, thread=False,
                        on_event=lambda line, status, info: events.append((line.text, status, info.get("why"))))
        calls = PitCalls()
        self.run_calls(calls, lap=10, frac=0.1, t=400)               # "Box this lap." said
        ann.add(Line(READOUT, True, clock()))                         # Bernie's plan, asked late in the lap
        ann.pump()
        (remind,) = self.run_calls(calls, lap=10, frac=0.8, t=450)
        ann.add(Line(str(remind), True, clock(), until=remind.until))
        for frac in (0.85, 0.9, 0.94, 0.96):
            clock.t += 2.0
            ann.pump()
            ann.set_moment(car_moment(make_state(lap=10, frac=frac)))
        clock.t += 20.0
        ann.pump()
        self.assertEqual(player.started, [READOUT])
        self.assertIn(("Box, box. Box this lap.", "dropped", "past the pit entry"), events)


# -- the traffic warnings: held behind an urgent line, said after it if still true --------------------------

def closing(tr, start_gap, until_gap, busy=lambda gap: False, pit=lambda gap: False, dropped=None, dt=0.1):
    """A Hypercar gaining 0.2 s a second on the GT3 player (as test_traffic.chase); `busy(gap)`: an
    urgent line being said then; `dropped(call)`: True to have the voice drop that call unsaid.
    Returns [(gap, words), ...] said, and the states."""
    said, states, t = [], [], 100.0
    me_frac, hy_frac = 0.5, 0.5 - start_gap / 100.0
    n = 0
    while True:
        gap = (me_frac - hy_frac) * 100.0
        if gap < until_gap:
            break
        cars = [car(1, "GT3", me_frac, 120.0), car(2, "Hypercar", hy_frac, 100.0, number="7", in_pit=pit(gap))]
        states.append(tr.update(snap(t, cars), urgent_busy=busy(gap)))
        for c in tr.calls:
            n += 1
            c.cid = n
            if dropped is not None and dropped(c):
                tr.voice_event(c.cid, "dropped", "stale")
            else:
                said.append((round(gap, 2), str(c)))
        me_frac += dt / 120.0
        hy_frac += dt / 120.0 + 0.2 * dt / 100.0
        t += dt
    return said, states


class TrafficHeldTests(unittest.TestCase):
    def test_held_while_an_urgent_line_plays_then_said_at_the_step_of_then(self):
        tr = Traffic()
        said, states = closing(tr, 7.0, 0.3, busy=lambda gap: 1.1 < gap < 4.5)
        words = [w for _g, w in said]
        self.assertEqual(words, ["Hypercar behind, 5 seconds.", "Hypercar, 1 second."])
        self.assertLessEqual(said[1][0], 1.1)                       # said once the urgent line was over
        self.assertIn("urgent", [s["behind_wait"] for s in states])
        self.assertIsNone(states[-1]["behind_wait"])

    def test_still_said_after_a_short_urgent_line(self):
        said, _ = closing(Traffic(), 7.0, 0.3, busy=lambda gap: 2.6 < gap < 3.3)
        self.assertEqual([w for _g, w in said],
                         ["Hypercar behind, 5 seconds.", "Hypercar, 3 seconds.", "Hypercar, 1 second."])
        self.assertLessEqual(said[1][0], 2.6)

    def test_not_said_when_no_longer_true(self):
        # The Hypercar went into the pit lane while the urgent line played: nothing about it after.
        said, _ = closing(Traffic(), 7.0, 0.3, busy=lambda gap: gap < 3.5, pit=lambda gap: gap < 3.0)
        self.assertEqual([w for _g, w in said], ["Hypercar behind, 5 seconds."])

    def test_a_call_the_voice_drops_unsaid_is_due_again(self):
        first = []

        def drop_first_three(call):
            if str(call) == "Hypercar, 3 seconds." and not first:
                first.append(call)
                return True
            return False

        said, _ = closing(Traffic(), 7.0, 0.3, dropped=drop_first_three)
        self.assertEqual([w for _g, w in said],
                         ["Hypercar behind, 5 seconds.", "Hypercar, 3 seconds.", "Hypercar, 1 second."])
        self.assertEqual(len(first), 1)

    def test_a_call_replaced_by_a_newer_one_is_not_due_again(self):
        tr = Traffic()

        def replaced(call):
            if str(call) == "Hypercar, 3 seconds.":
                tr.voice_event(call.cid, "dropped", "a newer call came")
            return False                                            # (closing() hears it as said)

        said, _ = closing(tr, 7.0, 0.3, dropped=replaced)
        self.assertEqual([w for _g, w in said],
                         ["Hypercar behind, 5 seconds.", "Hypercar, 3 seconds.", "Hypercar, 1 second."])
        self.assertEqual(len(tr._unsaid), 0)

    def test_a_drop_of_another_session_or_status_is_ignored(self):
        tr = Traffic()
        tr.voice_event(None, "dropped", "stale")
        tr.voice_event(5, "done")
        tr.voice_event(77, "dropped", "stale")
        self.assertEqual(len(tr._unsaid), 0)

    def test_the_blue_flag_held_and_said_after_if_still_shown(self):
        tr = Traffic()
        cars = [car(1, "GT3", 0.5, 120.0)]
        heard = []
        for i, (blue, busy) in enumerate([(True, True), (True, True), (True, False), (True, False)]):
            st = tr.update(snap(100 + i, cars, blue_flag=blue), urgent_busy=busy)
            heard += [str(c) for c in tr.calls]
            if i == 0:
                self.assertEqual(st["behind_wait"], "urgent")
        self.assertEqual(heard, ["Blue flag."])
        self.assertEqual(st["blue_count"], 1)
        # Gone while the urgent line played: never said.
        tr = Traffic()
        for i, (blue, busy) in enumerate([(True, True), (False, True), (False, False)]):
            tr.update(snap(100 + i * 2, cars, blue_flag=blue), urgent_busy=busy)
            self.assertEqual(tr.calls, [])

    def test_the_blue_flag_dropped_unsaid_is_said_again_once(self):
        tr = Traffic()
        cars = [car(1, "GT3", 0.5, 120.0)]
        tr.update(snap(100, cars, blue_flag=True))
        (call,) = tr.calls
        call.cid = 1
        tr.voice_event(1, "dropped", "stale")
        st = tr.update(snap(101, cars, blue_flag=True))
        self.assertEqual([str(c) for c in tr.calls], ["Blue flag."])
        self.assertEqual(st["blue_count"], 1)
        tr.update(snap(102, cars, blue_flag=True))
        self.assertEqual(tr.calls, [])

    def test_the_slower_cars_call_dropped_unsaid_is_made_again(self):
        tr, t, me_frac, gap, said = Traffic(), 100.0, 0.2, 6.0, []
        dropped = False
        while gap > 1.6:
            cars = [car(1, "Hypercar", me_frac, 100.0), car(2, "GT3", me_frac + gap / 100.0, 120.0),
                    car(9, "GT3", me_frac - 0.4, 120.0, place=1)]
            tr.update(snap(t, cars))
            for c in tr.calls:
                c.cid = int(t * 10)
                if not dropped:
                    dropped = True
                    tr.voice_event(c.cid, "dropped", "an urgent call came")
                else:
                    said.append(str(c))
            t, me_frac, gap = t + 0.1, me_frac + 0.001, gap - 0.1 / 6.0
        self.assertTrue(dropped)
        self.assertEqual(said, ["GT3 ahead, 3 seconds."])


# -- the app: the moment, the urgent line and a new session ---------------------------------------------------

class _End(BaseException):
    pass


class TimedWindowsPlayer:
    """The Windows voice's player, faked: 'plays' a line for 0.3 s a word of real time."""
    available = True

    def __init__(self):
        self.started, self.stopped, self.until = [], 0, 0.0

    def set_speed(self, speed):
        pass

    def prepare(self, line):
        return line

    def start(self, line):
        self.started.append(line.text)
        self.until = time.monotonic() + 0.3 * len(line.text.split())

    def busy(self):
        return time.monotonic() < self.until

    def stop(self):
        self.stopped += 1
        self.until = 0.0

    def close(self):
        pass


class Waiting:
    """A source with no game yet."""

    def poll(self):
        raise SourceNotReady("no game")


class AppTests(unittest.TestCase):
    def test_a_new_session_clears_the_voice_queue(self):
        app = App(Waiting, log_dir=None, use_claude=False)
        self.addCleanup(app.close)
        player = TimedWindowsPlayer()
        sp = Speaker(on=True, engine="windows", windows=player, piper=PiperVoice(None))
        self.addCleanup(sp.close)
        events = []
        sp.on_event = lambda line, status, info: events.append((line.text, status, info.get("why")))
        app.speaker = sp
        sp.say("one two three four five six")                      # being said
        self.assertTrue(wait_until(lambda: player.started))
        sp.say("Box this lap. Fuel, 62 litres.")                  # waiting
        sp.say("Gap ahead 2 seconds.", urgent=False)
        app._new_engineer()
        self.assertIn(("Box this lap. Fuel, sixty-two litres.", "dropped", "session over"), events)
        self.assertTrue(wait_until(lambda: ("one two three four five six", "done", None) in events))
        self.assertEqual(player.stopped, 0)                        # the line being said is let finish
        self.assertEqual(player.started, ["one two three four five six"])

    def test_the_app_tells_the_voice_where_the_car_is_and_holds_traffic_behind_an_urgent_line(self):
        from race_engineer.simulator import Simulator
        sim = Simulator(race_minutes=30, seed=3)
        heard, moments, busy_seen = [], [], []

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
                return [Call("Box, box. All New Mediums.", urgent=True, until={"at": 3.95, "track": True})]

            def voice_event(self, cid, status):
                pass

        class FakeTraffic:
            calls = []

            def update(self, snap, state, profile, voice_free=True, info_spaced=False, urgent_busy=False):
                busy_seen.append(urgent_busy)
                return {}

            def hold_back(self, why):
                return False

            def phrases(self):
                return []

        class Ear(Speaker):
            def __init__(self):
                super().__init__(on=False, piper=PiperVoice(None))

            def say(self, text, urgent=True, even_if_off=False, **kw):
                heard.append((str(text), kw.get("until")))
                return True

            def set_moment(self, moment):
                moments.append(moment)

            def urgent_busy(self):
                return True

        app = App(Source, log_dir=None, use_claude=False, hz=1000.0)
        self.addCleanup(app.close)
        app.speaker, app.calls, app.traffic = Ear(), Calls(), FakeTraffic()
        with self.assertRaises(_End):
            app.run_forever()
        self.assertEqual(heard[0], ("Box, box. All New Mediums.", {"at": 3.95, "track": True}))
        self.assertTrue(moments and all(set(m) >= {"lap", "in_pit"} for m in moments if m))
        self.assertTrue(busy_seen and all(busy_seen))

    def test_a_traffic_call_gets_its_number_so_a_drop_is_heard(self):
        app = App(Waiting, log_dir=None, use_claude=False)
        self.addCleanup(app.close)
        sp = Recorder(Clock(), [])
        app.speaker = sp
        tr = app.traffic
        from race_engineer.traffic import TrafficCall
        call = TrafficCall("Hypercar, 3 seconds.", 1.5, "traffic")
        call.undo = ("blue", 0)
        tr._sent.append(call)
        app._say(call, src="traffic", urgent=False, priority=TRAFFIC, stale_s=1.5, tag="traffic")
        self.assertIsNotNone(call.cid)
        # A line of the last session's radio log with the same number (the Piper helper's report of
        # the lines a new session dropped comes a moment later): not this session's call.
        from race_engineer.radiolog import RadioLog
        app._voice_event(Line("Hypercar, 3 seconds.", False, 0.0, cid=call.cid, owner=RadioLog()),
                         "dropped", {"why": "session over"})
        self.assertEqual(list(tr._unsaid), [])
        app._voice_event(Line("Hypercar, 3 seconds.", False, 0.0, cid=call.cid, owner=app.radio_log),
                         "dropped", {"why": "stale"})
        self.assertEqual(list(tr._unsaid), [call])


if __name__ == "__main__":
    unittest.main()
