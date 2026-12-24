"""Ask Bernie: quiet while it answers (bernie.AskBernie.answering, server.App._speak, radio.py,
pitcalls.py). While the plan is worked out (Claude can take up to 20 s) the routine calls wait, so
none starts that the plan would cut off; the safety calls still go at once; once the plan is said the
held calls go if still true and fresh, and one too old by then is dropped, never said late.

Fake clocks, a fake Claude (no network call), a voice that is a list (nothing is played), the radio
log in a temporary folder only."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from race_engineer import bernie  # noqa: E402
from race_engineer.model import SourceNotReady  # noqa: E402
from race_engineer.pitcalls import PitCalls  # noqa: E402
from race_engineer.radio import Radio, RadioCall  # noqa: E402
from race_engineer.radiolog import RadioLog  # noqa: E402
from race_engineer.server import App  # noqa: E402
from race_engineer.traffic import TrafficCall  # noqa: E402
from race_engineer.voice import INFO, TRAFFIC  # noqa: E402
from test_ask_bernie import GOOD, Clock, FakeEngineer, HeldThread, calc  # noqa: E402
from test_gap_sector_calls import race_state, rival  # noqa: E402
from test_radio import car, snap, state as radio_state  # noqa: E402

sys.path.insert(0, str(ROOT / "tools"))
import radio_log  # noqa: E402

GAPS = "Gap ahead 2.4 seconds. Gap behind 1.8 seconds."
WHY = bernie.QUIET_WHY


class FakeClaude:
    """A Claude link that is up: its answer is GOOD, given when the test runs the held thread."""
    enabled, available, credential, state = True, True, "test", "ready"

    def ask_once(self, system, schema, payload, timeout_s=None):
        return dict(GOOD)


class Ear:
    """The voice: a list of (words, urgent, priority, stale_s). An urgent line keeps it busy until
    the test says it is done (free_now)."""

    def __init__(self):
        self.lines, self.busy = [], False
        self.last = self.last_worded_at = None

    def say(self, text, urgent=True, even_if_off=False, **kw):
        self.lines.append((str(text), urgent, kw.get("priority"), kw.get("stale_s")))
        if urgent:
            self.busy = True
        return True

    def free(self):
        return not self.busy

    def free_now(self):
        self.busy = False

    def urgent_busy(self):
        return self.busy

    def set_moment(self, moment):
        pass

    def precache(self, texts):
        pass

    def clear(self, why=""):
        pass

    def status(self):
        return {}

    def words(self):
        return [w for w, *_ in self.lines]


class FakeRadio:
    """The radio's part in _speak: its calls this update are the ones the test gives it."""

    def __init__(self):
        self.calls, self.next, self.held_why, self.spoken = [], [], [], []

    def spacing(self, now=None):
        return False

    def note_laps(self, snap_):
        pass

    def update(self, snap_, state, lap_log, voice_free=True, hold_why=None):
        self.held_why.append(hold_why)
        self.calls, self.next = self.next, []
        return {}

    def hold_back(self, why):
        return False

    def spoke(self, words, now=None):
        self.spoken.append(str(words))


class FakeTraffic:
    def __init__(self):
        self.calls, self.next = [], []

    def update(self, snap_, state, profile, voice_free=True, info_spaced=False, urgent_busy=False):
        self.calls, self.next = self.next, []
        return {}

    def hold_back(self, why):
        return False

    def phrases(self):
        return []


class Waiting:
    def poll(self):
        raise SourceNotReady("no game")


def log_rows(path):
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()[1:] if x.strip()]


class AnsweringTests(unittest.TestCase):
    """AskBernie.answering(): from the press until the plan is handed over, at most 20 s from asking."""

    def setUp(self):
        HeldThread.held = []
        self.clock = Clock()

    def test_while_claude_works_and_at_most_20_seconds(self):
        b = bernie.AskBernie(on=True, strategist=FakeClaude(), clock=self.clock, thread=HeldThread)
        eng = FakeEngineer(calc())
        self.assertFalse(b.answering())                    # nothing asked
        self.assertEqual(b.press(), "ask")
        self.assertTrue(b.answering())                     # pressed: quiet at once
        self.assertIsNone(b.tick(eng))                     # Claude asked, no answer yet
        self.clock.t += 19.9
        self.assertTrue(b.answering())
        self.clock.t += 0.2                                # 20 s with no answer: this update's tick
        self.assertTrue(b.answering())                     # ... hands the app's own sums over first
        got = b.tick(eng)
        self.assertEqual(got["source"], "fallback")        # the app's own sums said then
        self.assertFalse(b.answering())

    def test_never_past_the_20_seconds_and_its_slack(self):
        b = bernie.AskBernie(on=True, strategist=FakeClaude(), clock=self.clock, thread=HeldThread)
        b.press()
        b.tick(FakeEngineer(calc()))                       # Claude asked, no answer yet
        self.clock.t += bernie.CLAUDE_WAIT_S + bernie.QUIET_SLACK_S - 0.05
        self.assertTrue(b.answering())
        self.clock.t += 0.1                                # no tick handed anything over: over anyway
        self.assertFalse(b.answering())
        self.assertEqual(b.phase, "checking")

    def test_ends_when_the_plan_is_handed_over(self):
        b = bernie.AskBernie(on=True, strategist=FakeClaude(), clock=self.clock, thread=HeldThread)
        eng = FakeEngineer(calc())
        b.press()
        b.tick(eng)
        self.clock.t += 4.0
        HeldThread.held[-1].run()                          # Claude answers
        self.assertTrue(b.answering())                     # ... still quiet until it is said
        self.assertEqual(b.tick(eng)["source"], "claude")
        self.assertFalse(b.answering())

    def test_the_apps_own_sums_and_switched_off(self):
        b = bernie.AskBernie(on=True, strategist=None, clock=self.clock)
        b.press()
        self.assertTrue(b.answering())
        self.assertEqual(b.tick(FakeEngineer(calc()))["source"], "calculated")
        self.assertFalse(b.answering())
        b = bernie.AskBernie(on=True, strategist=FakeClaude(), clock=self.clock, thread=HeldThread)
        b.press()
        b.tick(FakeEngineer(calc()))
        b.set_on(False)
        self.assertFalse(b.answering())

    def test_a_plan_worked_out_again_does_not_start_the_20_seconds_again(self):
        b = bernie.AskBernie(on=True, strategist=FakeClaude(), clock=self.clock, thread=HeldThread)
        eng = FakeEngineer(calc(), lap=10)
        b.press()
        b.tick(eng)
        self.clock.t += 12.0
        HeldThread.held[-1].run()
        eng.lap = 12                                       # its box lap (11) went by: worked out again
        self.assertIsNone(b.tick(eng))
        eng.plan = calc({"current_lap": 12})
        b.tick(eng)                                        # asked again
        self.assertTrue(b.answering())
        self.clock.t += 8.5                                # 20.5 s from the first ask
        self.assertTrue(b.answering())                     # (within the slack)
        self.clock.t += 1.0                                # 21.5 s: not 20 s from the second ask
        self.assertFalse(b.answering())


class RadioHoldTests(unittest.TestCase):
    def test_held_calls_wait_and_the_safety_ones_go(self):
        rows = []

        class Rec(RadioLog):
            def event(self, kind, cid, **fields):
                rows.append((kind, cid, fields.get("why")))

        r = Radio(log=Rec())
        r.update(snap(100, [car(1, 0.1)]), radio_state(100), [])
        r._hold("Car #7 is out.", 100, 180, None)
        r._hold("Track limits, 3 of 4.", 100, 120, "limits")
        heard = []
        for t in range(101, 130):
            r.update(snap(t, [car(1, 0.1 + (t - 100) / 100)]), radio_state(t), [], hold_why=WHY)
            heard += [str(c) for c in r.calls]
        self.assertEqual(heard, ["Track limits, 3 of 4."])          # the track limits as ever
        out_cid = next(cid for kind, cid, _ in rows if kind == "made")
        self.assertIn(("held", out_cid, WHY), rows)
        for t in range(130, 160):                                    # Ask Bernie has answered
            r.update(snap(t, [car(1, 0.1 + (t - 100) / 100)]), radio_state(t), [])
            heard += [str(c) for c in r.calls]
        self.assertEqual(heard, ["Track limits, 3 of 4.", "Car #7 is out."])


class PitCallsHoldTests(unittest.TestCase):
    def lap(self, calls, t0, seconds, lap=5, **kw):
        said = []
        for i in range(int(seconds * 2)):
            said += calls.update(race_state(t0 + i * 0.5, lap=lap, **kw.get("state", {})), hold_why=kw.get("hold"))
        return said

    def test_the_gap_call_waits_and_goes_after_if_still_wanted(self):
        calls = PitCalls()
        calls.update(race_state(0.0, lap=4))
        self.assertEqual(self.lap(calls, 100.0, 10.0, hold=WHY), [])
        self.assertEqual(self.lap(calls, 110.0, 2.0), [GAPS])

    def test_a_gap_that_closed_meanwhile_is_dropped(self):
        calls = PitCalls()
        calls.update(race_state(0.0, lap=4))
        self.assertEqual(self.lap(calls, 100.0, 10.0, hold=WHY), [])
        close = {"ahead": rival(0.8), "behind": rival(0.5)}
        self.assertEqual(self.lap(calls, 110.0, 5.0, state={"rivals": close}), [])

    def test_the_box_countdown_goes_and_a_stale_best_sector_is_dropped(self):
        calls = PitCalls()
        calls.update(race_state(0.0, lap=4, until=4))
        sector = {"lap": 5, "sector": 1, "time_s": 31.42, "at_s": 100.0}
        said = self.lap(calls, 100.0, 10.0, hold=WHY, state={"until": 3, "sector": sector})
        self.assertEqual(said, ["Box in 3 laps. Fuel, 40 litres."])  # the pit call as ever
        said = self.lap(calls, 110.0, 5.0, state={"until": 3, "sector": sector})
        self.assertNotIn("Fastest sector 1, 31.42.", said)            # 8 s after the sector: not said late

    def test_what_the_damage_costs_still_goes(self):
        calls = PitCalls()
        dmg = {"cost": {"n": 1, "advice": {"words": "Damage costs 0.8 a lap.", "stop_made": False}}}

        def damaged(t, lap):
            return dict(race_state(t, lap=lap), damage=dmg)
        calls.update(dict(race_state(0.0, lap=4)))
        said = []
        for i in range(10):
            said += calls.update(damaged(10.0 + i * 0.5, 4), hold_why=WHY)
        self.assertEqual(said, ["Damage costs 0.8 a lap."])


class AppQuietTests(unittest.TestCase):
    """The app's update: the routine calls wait while Claude works, the safety calls do not."""

    def setUp(self):
        HeldThread.held = []
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        app = self.app = App(Waiting, log_dir=None, use_claude=False, voice=False)
        self.addCleanup(app.close)
        self.clock = Clock(1000.0)
        app.bernie = bernie.AskBernie(on=True, strategist=FakeClaude(), clock=self.clock, thread=HeldThread)
        self.eng = FakeEngineer(calc())
        self.eng.profile, self.eng.lap_log, self.eng.rain = None, [], None
        app.engineer = self.eng
        app.speaker = self.ear = Ear()
        app.radio, app.traffic = FakeRadio(), FakeTraffic()
        app.calls = PitCalls(log=app.radio_log)
        app.waiting = None
        app._fresh = lambda: True
        self.log = self.dir / "radio.jsonl"
        app.radio_log.live(lambda: (self.log, {"track": "test"}))
        self.addCleanup(app.radio_log.close)

    def step(self, t, lap=5, **kw):
        """One update of the app at session time t (the fake clock moves with it)."""
        self.clock.t = 1000.0 + t
        self.app._bernie_tick()
        self.app._speak(SimpleNamespace(elapsed_s=t), race_state(t, lap=lap, **kw))

    def drive(self, t0, seconds, **kw):
        for i in range(int(seconds * 2)):
            self.step(t0 + i * 0.5, **kw)

    def press(self, t):
        self.clock.t = 1000.0 + t
        self.assertEqual(self.app.ask_bernie("key"), (True, bernie.CHECKING_WORDS))
        self.ear.free_now()                                 # "We are checking." said

    def plan_words(self):
        return [w for w in self.ear.words() if w.endswith(bernie.LOCK_PROMPT)]

    def test_a_gap_call_due_while_claude_works_waits_and_is_said_after_the_plan(self):
        self.step(0.0, lap=4)                               # the line seen
        self.press(99.0)
        self.drive(100.0, 10.0)                             # the gap call due at 102.5: held
        self.assertEqual(self.ear.words(), [bernie.CHECKING_WORDS])
        HeldThread.held[-1].run()                           # Claude answers
        self.step(110.0)
        self.assertEqual(len(self.plan_words()), 1)        # the plan, at once and whole
        self.drive(110.5, 3.0)                              # ... being said: nothing else starts
        self.assertEqual(len(self.ear.words()), 2)
        self.ear.free_now()                                 # the plan said to the end
        self.drive(113.5, 2.0)
        self.assertEqual(self.ear.words()[2:], [GAPS])
        rows = log_rows(self.log)
        gap = next(r for r in rows if r["event"] == "made" and r.get("tag") == "gap")
        self.assertIn(WHY, [r.get("why") for r in rows if r["event"] == "held" and r["id"] == gap["id"]])
        quiet = [r for r in rows if r["event"] == "bernie" and r.get("what") == "quiet"]
        self.assertEqual([q["ended"] for q in quiet], ["plan said"])
        self.assertEqual(quiet[0]["held_s"], 10.0)                # from the first update after the press
        report = radio_log.bernie_report(radio_log.read_bernie(self.log))
        self.assertTrue(any(x.endswith("routine calls held 10.0s while it answered (plan said)") for x in report),
                        report)

    def test_a_traffic_call_and_a_box_call_during_the_wait_are_said_at_once(self):
        self.step(0.0, lap=4, until=4)
        self.press(99.0)
        self.app.traffic.next = [TrafficCall("Hypercar, 3 seconds.", 1.5, "traffic")]
        self.step(100.0, until=3)
        self.assertEqual(self.ear.lines[1][:3], ("Hypercar, 3 seconds.", False, TRAFFIC))
        self.drive(100.5, 5.0, until=3)
        self.assertIn("Box in 3 laps. Fuel, 40 litres.", self.ear.words())   # the countdown as ever
        self.assertNotIn(GAPS, self.ear.words())
        self.assertTrue(self.app.bernie.answering())

    def test_a_held_lap_time_too_old_is_dropped_and_a_fresh_one_said_with_what_is_left(self):
        self.step(0.0, lap=4)
        self.press(99.0)
        old = RadioCall("Lap 1:49.3.", INFO, 15.0, "lap_time", cid=self.app.radio_log.new_id())
        self.app.radio.next = [old]
        self.step(100.0)                                    # made at the line: held
        self.assertEqual(self.ear.words(), [bernie.CHECKING_WORDS])
        self.drive(100.5, 16.0)                             # 16 s on, Claude still working
        HeldThread.held[-1].run()
        self.step(117.0)
        self.ear.free_now()
        self.drive(117.5, 3.0)
        self.assertNotIn("Lap 1:49.3.", self.ear.words())   # never said late
        rows = log_rows(self.log)
        whys = [(r["event"], r.get("why")) for r in rows if r["id"] == old.cid]
        self.assertEqual(whys[:2], [("held", WHY), ("dropped", "too old: Ask Bernie answering")])

    def test_a_held_lap_time_still_fresh_goes_with_what_is_left_of_its_time(self):
        self.step(0.0, lap=4)
        self.press(99.0)
        lap_time = RadioCall("Lap 1:49.3.", INFO, 15.0, "lap_time", cid=self.app.radio_log.new_id())
        self.app.radio.next = [lap_time]
        self.step(100.0)
        HeldThread.held[-1].run()
        self.step(104.0)                                    # the plan, 4 s after the line
        self.ear.free_now()
        self.step(108.0)
        said = [x for x in self.ear.lines if x[0] == "Lap 1:49.3."]
        self.assertEqual(len(said), 1)
        self.assertAlmostEqual(said[0][3], 7.0)             # 15 s from the line, 8 s gone
        self.assertEqual(self.ear.words().index("Lap 1:49.3."), 2)    # after the plan
        self.assertEqual(self.app.radio.spoken, ["Lap 1:49.3."])     # the radio's next waits for it

    def test_after_20_seconds_with_no_answer_everything_resumes(self):
        self.step(0.0, lap=4)
        self.press(99.0)
        self.drive(100.0, 19.5)                             # Claude asked at 100: never answers
        self.assertEqual(self.ear.words(), [bernie.CHECKING_WORDS])
        self.assertEqual(self.app.radio.held_why[-1], WHY)
        self.step(120.5)                                    # 20.5 s: the app's own sums
        self.assertEqual(len(self.plan_words()), 1)
        self.assertTrue(self.plan_words()[0].startswith(bernie.FALLBACK_WORDS))
        self.assertFalse(self.app.bernie.answering())
        self.ear.free_now()
        self.step(121.0)
        self.assertEqual(self.ear.words()[2:], [GAPS])
        self.assertIsNone(self.app.radio.held_why[-1])      # the radio's held calls go on too

    def test_a_new_session_drops_what_was_held(self):
        self.step(0.0, lap=4)
        self.press(99.0)
        self.app.radio.next = [RadioCall("Lap 1:49.3.", INFO, 15.0, "lap_time", cid=self.app.radio_log.new_id())]
        self.step(100.0)
        self.assertEqual(len(self.app._quiet_held), 1)
        self.app.engineer = None                            # (the fake has no race to queue)
        self.app._new_engineer()
        self.assertEqual(self.app._quiet_held, [])



class _End(BaseException):
    pass


class LoopOrderTests(unittest.TestCase):
    def test_ask_bernie_goes_before_the_calls_in_each_update(self):
        """The plan (or the app's own sums at 20 s) handed over in an update goes ahead of that update's
        calls: none is released in the moment before the plan comes and cut off by it."""
        from race_engineer.simulator import Simulator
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

        app = App(Source, log_dir=None, use_claude=False, voice=False, hz=1000.0)
        self.addCleanup(app.close)
        order = []
        app._bernie_tick = lambda: order.append("bernie")
        app._speak = lambda snap_, state: order.append("calls")
        with self.assertRaises(_End):
            app.run_forever()
        self.assertTrue(order)
        self.assertEqual(order, ["bernie", "calls"] * (len(order) // 2))

if __name__ == "__main__":
    unittest.main()
