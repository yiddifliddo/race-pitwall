"""Track Guide Mode wired into the engine (server.py, pitcalls.py, run.py): the one gate in App._say and
what it lets through, the damage calls' short words, the keys, Ask Bernie, the addresses that are
refused, /api/health's "mode", state["track_guide"], and whole runs through the app's own loop.

No game, no sound, no network, no file written: the demo race (race_engineer.simulator) and the
made-up car of test_trackguide stand in for the game, the voice is a list (test_pitcalls.QuietSpeaker)
and the corner data is the made-up layout of test_trackguide. The server tests run a real server on
127.0.0.1 on a port from RACE_ENGINEER_TEST_PORTS (8780-8789).
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import socket
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_limiter  # noqa: E402
import test_lostparts  # noqa: E402
import test_punctures  # noqa: E402
import test_trackguide as tgt  # noqa: E402
from test_pitcalls import QuietSpeaker  # noqa: E402

from race_engineer import keys, pitcalls, server, trackguide, voice  # noqa: E402
from race_engineer.pitcalls import Call, PitCalls  # noqa: E402
from race_engineer.radio import RadioCall  # noqa: E402
from race_engineer.radiolog import RadioLog  # noqa: E402
from race_engineer.server import (GUIDE_BLOCKED, GUIDE_NO_BERNIE, GUIDE_NO_DATARUN, GUIDE_NO_PLAN, App, guide_mode,  # noqa: E402
                                  guide_pass, make_handler)
from race_engineer.simulator import Simulator  # noqa: E402
from race_engineer.strategist import Strategist  # noqa: E402
from race_engineer.traffic import TrafficCall  # noqa: E402
from race_engineer.trackguide import DISABLED_WORDS, ON_WORDS, OPENING  # noqa: E402

GUIDE, ENGINEER = "track-guide", "engineer"


class _EndLoop(BaseException):
    """Ends App.run_forever in a test (it only catches Exception)."""


class Log(RadioLog):
    """A radio log that also keeps every event in a list (it is never live: nothing is written)."""

    def __init__(self, first_id: int = 0):
        super().__init__(first_id)
        self.rows = []

    def event(self, kind, cid, **fields):
        self.rows.append((kind, cid, fields))
        return super().event(kind, cid, **fields)

    def of(self, kind):
        return [(cid, f) for k, cid, f in self.rows if k == kind]


def demo_app(mode=GUIDE, voice_on=True, **kw):
    """The app on the demo race, its voice a list and its radio log kept."""
    app = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False, mode=mode, **kw)
    app.speaker = QuietSpeaker(on=voice_on)
    app.radio_log = Log()
    for part in (app.radio, app.calls, app.traffic):
        part.log = app.radio_log
    return app


def heard(app):
    """What reached the voice, as it was worded."""
    return [line.text for line in app.speaker.lines]


def as_said(words):
    """The words as the voice is given them (its numbers in words)."""
    return voice.spoken(voice.plain(str(words)))


def free_port():
    low, _, high = os.environ.get("RACE_ENGINEER_TEST_PORTS", "8780-8789").partition("-")
    for port in range(int(low), int(high or low) + 1):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise unittest.SkipTest("no free port in RACE_ENGINEER_TEST_PORTS")


# What Track Guide Mode never says (the driver's list), each as the app hands it to App._say:
# (what it is, the line, the keywords of App._say).
def pit(words, kind, urgent=True):
    return Call(words, urgent=urgent, kind=kind), dict(src="pit", urgent=urgent)


def radio(words, tag, priority=voice.INFO):
    return RadioCall(words, priority=priority, tag=tag), dict(src="radio", urgent=False, priority=priority, tag=tag)


def traffic(words, tag, priority=voice.TRAFFIC):
    return (TrafficCall(words, 3.0, tag, priority=priority),
            dict(src="traffic", urgent=False, priority=priority, tag=tag))


MUTED = (
    ("a local yellow", *pit("Yellow in sector two.", "yellow")),
    ("a stopped car ahead", *pit("Stopped car ahead, on the left.", "hazard")),
    ("a blue flag", *traffic("Blue flag.", "blue")),
    ("a faster class behind", *traffic("Hypercar, 3 seconds.", "traffic")),
    ("a car of the class lapping", *traffic("Leader behind, 2 seconds.", "lapping")),
    ("slower cars ahead", *traffic("GT3 traffic ahead.", "slower", voice.INFO)),
    ("clear", *radio("Clear.", "clear", voice.TRAFFIC)),
    ("a penalty", *pit("Drive-through penalty. Box this lap.", "penalty")),
    ("a penalty's lap", *pit("Serve the penalty this lap.", "penalty_lap")),
    ("track limits", *radio("Track limits, 3 of 4.", "limits")),
    ("tyres cold", *radio("Tyres cold. Build them up.", "tyres", voice.TRAFFIC)),
    ("the lap time", *radio("1:52.3.", "lap_time")),
    ("the lap call", *radio("Lap 12. Gap ahead 2.1.", "lap")),
    ("a best sector", *pit("Sector two, 34.2. Fastest.", "sector", urgent=False)),
    ("the gaps", *pit("Gap ahead 2.1. Gap behind 4.0.", "gap", urgent=False)),
    ("the pace", *radio("Pace 0.3 off the car ahead.", "pace")),
    ("the plans", *pit("Plans ready. Plan A, one stop.", "plans", urgent=False)),
    ("a plan changed", *pit("Plan changed. Box lap 16.", "plan_changed")),
    ("the pit window", *pit("Pit window open. Box between lap 14 and 18.", "window", urgent=False)),
    ("box in 5 laps", *pit("Box in 5 laps.", "five")),
    ("box in 3 laps", *pit("Box in 3 laps.", "three")),
    ("box next lap", *pit("Box next lap.", "next")),
    ("box this lap", *pit("Box this lap. Fuel, 40 litres. All New Mediums.", "box")),
    ("box now", *pit("Box now. Not enough fuel for another lap.", "now")),
    ("the box reminder", *pit("Box, box.", "remind")),
    ("in the pits", *pit("In the pits. Fuel, 40 litres.", "pit_in")),
    ("the rejoin", *pit("Out P14.", "out")),
    ("the fuel ratio", *pit("Fuel ratio 0.82.", "ratio")),
    ("the tyre warning", *pit("Tyres near the wear limit. Box this lap.", "tyres")),
    ("what the damage costs", *pit("Damage costs 0.4 a lap.", "damage_cost", urgent=False)),
    ("a retirement", *radio("Car 51 is out.", "out")),
    ("an incident", *radio("Contact. Check the car.", "incident")),
    ("the data run", *pit("This car needs fuel ratio 0.86.", "datarun", urgent=False)),
    ("the race brief", *pit("Race plan: one stop. Box lap 17.", "brief", urgent=False)),
    ("the brief's note", *pit("That plan is for another track.", "brief_note", urgent=False)),
    ("the brief's reminder", *pit("Race start: 92 litres.", "brief_remind", urgent=False)),
    ("rain starting", *pit("Rain starting.", "rain", urgent=False)),
    ("rain stopping", *pit("Rain stopping.", "rain_stop", urgent=False)),
    ("the track drying", *pit("Track drying.", "drying", urgent=False)),
    ("the crossover", *pit("Box for wets.", "cross")),
    ("a pit call of no kind", Call("Box this lap."), dict(src="pit", urgent=True)),
    ("Ask Bernie checking", "We are checking.", dict(src="bernie", urgent=True, tag="bernie")),
    ("Ask Bernie's plan", Call("Box next lap. Fuel, 30 litres."), dict(src="bernie", urgent=True, tag="bernie_plan")),
    ("a key's report", "No plans yet.", dict(src="key", urgent=True)),
    ("the gaps key", Call("Gap ahead 2.1.", urgent=False), dict(src="key", urgent=False, priority=voice.TRAFFIC,
                                                               tag="gaps")),
)


class GatePureTests(unittest.TestCase):
    def test_what_goes_through(self):
        self.assertEqual(guide_pass("Turn 1. Brake early.", "guide"), (True, None))
        self.assertEqual(guide_pass("Voice on.", "key", even_if_off=True), (True, None))
        self.assertEqual(guide_pass(voice.TEST_LINE, "voice test", even_if_off=True), (True, None))
        self.assertEqual(guide_pass(Call("Limiter.", kind="limiter"), "pit"), (True, None))
        self.assertEqual(guide_pass(Call("Limiter off.", kind="limiter"), "pit"), (True, None))
        # (A limiter call that came without its kind is still known by its words.)
        self.assertEqual(guide_pass(Call("Limiter."), "pit"), (True, None))
        self.assertEqual(guide_pass(Call("Limiter off."), "pit"), (True, None))

    def test_the_damage_calls_go_through_as_their_short_words(self):
        full = "Puncture, rear left. Box this lap. Fuel, 40 litres. Rear Tyres. Keep Fronts."
        self.assertEqual(guide_pass(Call(full, kind="puncture", short="Puncture, rear left. Box this lap."), "pit"),
                         (True, "Puncture, rear left. Box this lap."))
        same = "The front left tyre has failed. Box this lap."
        self.assertEqual(guide_pass(Call(same, kind="failed", short=same), "pit"), (True, None))
        # With iRacing's pits closed the call has no short words and is said as it was worded.
        self.assertEqual(guide_pass(Call("Puncture, front left. Pits closed.", kind="puncture"), "pit"), (True, None))
        # Only as a pit call: the same words from anywhere else are not said.
        self.assertEqual(guide_pass(Call(full, kind="puncture", short="x"), "key"), (False, None))

    def test_everything_else_is_stopped(self):
        for what, line, kw in MUTED:
            self.assertEqual(guide_pass(line, kw["src"]), (False, None), what)

    def test_the_mode_is_read_safely_from_a_stand_in_app(self):
        from types import SimpleNamespace
        self.assertFalse(guide_mode(SimpleNamespace()))
        self.assertFalse(guide_mode(SimpleNamespace(mode="engineer")))
        self.assertTrue(guide_mode(SimpleNamespace(mode="track-guide")))


class GateTests(unittest.TestCase):
    """App._say in Track Guide Mode, on the demo race (where the mode is disabled: the gate is the
    same active, in the warm-up or disabled)."""

    def setUp(self):
        self.app = demo_app()

    def test_every_muted_kind_is_stopped_before_the_voice(self):
        app = self.app
        for what, line, kw in MUTED:
            with self.subTest(what=what):
                before = len(app.radio_log.rows)
                self.assertFalse(app._say(line, **kw))
                self.assertEqual(heard(app), [])
                self.assertIsNone(app.speaker.last)                    # nor its "Last call:"
                self.assertIsNone(app.speaker.status()["last"])
                self.assertTrue(app.speaker.free())
                rows = app.radio_log.rows[before:]
                self.assertEqual([(k, f.get("why")) for k, _, f in rows if k == "dropped"], [("dropped", GUIDE_BLOCKED)])
                self.assertNotIn("voice off", [f.get("why") for _, _, f in rows])

    def test_a_line_with_no_number_yet_is_in_the_log_as_made_and_dropped(self):
        app = self.app
        self.assertFalse(app._say("No plans yet.", src="key", urgent=True))
        (made_cid, made), = app.radio_log.of("made")
        (drop_cid, drop), = app.radio_log.of("dropped")
        self.assertEqual((made["words"], made["src"], drop["why"]), ("No plans yet.", "key", GUIDE_BLOCKED))
        self.assertEqual(made_cid, drop_cid)

    def test_a_blocked_line_makes_no_voice_report_and_nothing_is_said_again(self):
        app, events = self.app, []
        app.speaker.on_event = lambda line, status, info: events.append((line.text, status))
        call = Call("Gap ahead 2.1.", urgent=False, cid=77, kind="gap")
        self.assertFalse(app._say(call, src="pit", urgent=False))
        self.assertEqual(events, [])
        self.assertEqual(app.calls._retry, {})

    def test_the_limiter_goes_through_with_its_exact_words(self):
        app = self.app
        calls, said = PitCalls(), []
        self.assertEqual(calls.update(test_limiter.make_state(100.0, False, False)), [])
        said += calls.update(test_limiter.make_state(100.5, True, False))
        self.assertEqual([(str(c), c.kind, c.short) for c in said], [("Limiter.", "limiter", None)])
        calls = PitCalls()
        for i in range(6):
            said += calls.update(test_limiter.make_state(100.0 + i * 0.5, True, True, lap=8))
        for i in range(1, 8):
            said += calls.update(test_limiter.make_state(103.0 + i * 0.5, False, True, lap=8))
        self.assertEqual([str(c) for c in said], ["Limiter.", "Limiter off."])
        for c in said:
            self.assertTrue(app._say(c, src="pit", urgent=c.urgent, stale_s=c.stale_s, until=c.until))
        self.assertEqual(heard(app), ["Limiter.", "Limiter off."])
        self.assertTrue(all(line.urgent for line in app.speaker.lines))
        self.assertEqual(app.radio_log.of("dropped"), [])

    def damage(self, state):
        """The one call PitCalls makes of `state`, and what Track Guide Mode says of it."""
        (call,) = PitCalls().update(state)
        app = demo_app()
        self.assertTrue(app._say(call, src="pit", urgent=call.urgent, stale_s=call.stale_s, until=call.until))
        (line,) = app.speaker.lines
        self.assertTrue(line.urgent)
        self.assertEqual(line.until, {"track": True})                  # still never in the pit lane
        self.assertEqual(line.cid, call.cid)                           # the same call in the radio log
        return str(call), call, line.text, app

    def test_a_puncture_is_the_warning_and_box_this_lap_only(self):
        take = test_punctures.stop(7, new_tyres=True, corners=["RL", "RR"])
        full, call, said, app = self.damage(test_punctures.make_state(lap=7, punctured=["RL"], take=take))
        self.assertEqual(full, "Puncture, rear left. Box this lap. Fuel, 40 litres. Rear Tyres. Keep Fronts.")
        self.assertEqual((call.kind, call.short), ("puncture", "Puncture, rear left. Box this lap."))
        self.assertEqual(said, "Puncture, rear left. Box this lap.")
        self.assertEqual(app.speaker.last, "Puncture, rear left. Box this lap.")
        (cid, row), = app.radio_log.of("reworded")
        self.assertEqual((cid, row["words"], row["why"]), (call.cid, said, GUIDE_BLOCKED))
        # With the stop not this lap the call is those words already: nothing to change.
        full, call, said, app = self.damage(test_punctures.make_state(lap=7, punctured=["FL"]))
        self.assertEqual((full, said), ("Puncture, front left. Box this lap.",) * 2)
        self.assertEqual(app.radio_log.of("reworded"), [])

    def test_a_lost_wheel_and_the_bodywork(self):
        take = test_lostparts.stop(7, repair=True, repair_s=44)
        full, call, said, _ = self.damage(test_lostparts.make_state(lap=7, wheels=["FL"], take=take))
        self.assertEqual(full, "You've lost the front left wheel. Box. Fuel, 40 litres. Keep These Tyres. "
                               "Repair the damage.")
        self.assertEqual(call.kind, "lost")
        self.assertEqual(said, "You've lost the front left wheel. Box this lap.")
        full, call, said, _ = self.damage(test_lostparts.make_state(lap=7, bodywork=True,
                                                                    take=test_lostparts.stop(7, repair=True)))
        self.assertEqual(full, "Bodywork off: heavy damage. Box this lap. Fuel, 40 litres. Keep These Tyres. "
                               "Repair the damage.")
        self.assertEqual(said, "Bodywork off: heavy damage. Box this lap.")
        # A wheel with no stop this lap: "Box." alone becomes the driver's "Box this lap." too.
        full, call, said, _ = self.damage(test_lostparts.make_state(lap=7, wheels=["RR"]))
        self.assertEqual((full, said), ("You've lost the rear right wheel. Box.",
                                        "You've lost the rear right wheel. Box this lap."))
        # A puncture found at the same moment stays in it, the fuel and the tyres do not.
        full, call, said, _ = self.damage(test_lostparts.make_state(
            lap=7, bodywork=True, punctured=["RR"], take=test_lostparts.stop(7, repair=True)))
        self.assertEqual(full, "Bodywork off: heavy damage. Puncture, rear right. Box this lap. Fuel, 40 litres. "
                               "Keep These Tyres. Repair the damage.")
        self.assertEqual(said, "Bodywork off: heavy damage. Puncture, rear right. Box this lap.")

    def test_a_failed_tyre(self):
        state = test_punctures.make_state(lap=7)
        state["tyres"]["failed"] = ["FL"]
        calls, said = PitCalls(), []
        for i in range(8):                                             # (it settles first: 2.5 s)
            state["session"]["elapsed_s"] = 100.0 + i * 0.5
            said += calls.update(state)
        (call,) = said
        self.assertEqual((str(call), call.kind, call.short),
                         ("The front left tyre has failed. Box this lap.", "failed",
                          "The front left tyre has failed. Box this lap."))
        self.assertTrue(self.app._say(call, src="pit", urgent=True, stale_s=call.stale_s, until=call.until))
        self.assertEqual(heard(self.app), ["The front left tyre has failed. Box this lap."])

    def test_no_fuel_or_tyre_word_gets_through_with_a_damage_call(self):
        take = test_punctures.stop(7, new_tyres=True, corners=["RL", "RR"])
        _, _, said, _ = self.damage(test_punctures.make_state(lap=7, punctured=["RL"], take=take))
        for word in ("fuel", "litre", "tyre", "medium", "energy", "ratio", "keep", "repair"):
            self.assertNotIn(word, said.lower())

    def test_the_voice_key_and_the_voice_test_still_speak(self):
        app = self.app
        self.assertEqual(app.key_action("voice"), (True, "Voice off."))
        self.assertEqual(app.key_action("voice"), (True, "Voice on."))
        status, reply = app.set_voice({"test": True})
        self.assertEqual(status, 200)
        self.assertEqual(heard(app), ["Voice off.", "Voice on.", as_said(voice.TEST_LINE)])

    def test_the_guides_own_lines_go_through_at_the_info_level(self):
        app = self.app
        line = trackguide.GuideLine("Turn 1. Brake early.", kind="tip", stale_s=1.5, until={"at": 3.25, "track": True})
        app._guide_lines = [line]
        app._guide_speak()
        (said,) = app.speaker.lines
        self.assertEqual((said.text, said.urgent, said.priority, said.tag, said.stale_s, said.until),
                         (as_said("Turn 1. Brake early."), False, voice.INFO, "guide", 1.5,
                          {"at": 3.25, "track": True}))
        self.assertEqual(app._guide_lines, [])
        self.assertEqual(app._guide_said, "Turn 1. Brake early.")


class EngineerModeTests(unittest.TestCase):
    """The race engineer (the default) is as it was: no gate, no track guide."""

    def test_the_default_is_the_race_engineer(self):
        app = demo_app(mode=ENGINEER)
        plain = App(lambda: Simulator(race_minutes=30, speed=20.0), log_dir=None, use_claude=False)
        for a in (app, plain):
            self.assertEqual(a.mode, "engineer")
            self.assertFalse(guide_mode(a))
            self.assertIsNone(a.track_guide)
            self.assertTrue(a.bernie.on)
            self.assertTrue(a.traffic.calls_on)
        for odd in ("", "Track guide", None, 3, "guide"):
            self.assertEqual(App(lambda: Simulator(race_minutes=30), log_dir=None, use_claude=False, mode=odd).mode,
                             "engineer", odd)
        for same in ("track-guide", "track_guide", " Track-Guide "):
            self.assertEqual(App(lambda: Simulator(race_minutes=30), log_dir=None, use_claude=False, mode=same).mode,
                             "track-guide", same)

    def test_nothing_is_stopped_and_every_call_is_worded_as_ever(self):
        app = demo_app(mode=ENGINEER)
        for what, line, kw in MUTED:
            app.speaker.lines.clear()
            self.assertTrue(app._say(line, **kw), what)
            self.assertEqual(heard(app), [as_said(line)], what)
        take = test_punctures.stop(7, new_tyres=True, corners=["RL", "RR"])
        (call,) = PitCalls().update(test_punctures.make_state(lap=7, punctured=["RL"], take=take))
        app.speaker.lines.clear()
        self.assertTrue(app._say(call, src="pit", urgent=True))
        self.assertEqual(app.speaker.last, "Puncture, rear left. Box this lap. Fuel, 40 litres. Rear Tyres. Keep Fronts.")
        self.assertEqual(app.radio_log.of("reworded"), [])
        self.assertNotIn(GUIDE_BLOCKED, [f.get("why") for _, _, f in app.radio_log.rows])

    def test_the_state_has_no_track_guide(self):
        app = demo_app(mode=ENGINEER, voice_on=False)
        seen = run_demo(app, passes=5)
        self.assertIn("track_guide", seen[-1])
        self.assertIsNone(seen[-1]["track_guide"])
        self.assertEqual(app._guide_lines, [])
        app._wait("Waiting for the game")
        waiting = json.loads(app.state_json)
        self.assertNotIn("track_guide", waiting)                       # the waiting state is as it always was
        self.assertEqual(set(waiting), {"waiting", "server_time", "voice", "claude", "bernie", "baseline", "data_run",
                                        "data_run_sessions", "race_brief", "rain_check", "saved_plans"})

    def test_the_keys_and_the_voice_switch_as_ever(self):
        app = demo_app(mode=ENGINEER)
        self.assertEqual(app.key_action("repeat"), (False, "Nothing said yet."))
        self.assertEqual(app.key_action("plans")[1], "No plans yet.")
        self.assertEqual(heard(app), ["Nothing said yet.", "No plans yet."])
        with mock.patch.object(server, "save_traffic", lambda path, on: None):
            status, reply = app.set_voice({"traffic": False})
            self.assertEqual((status, reply["traffic"], app.traffic.calls_on, app.traffic_calls),
                             (200, False, False, False))
            status, reply = app.set_voice({"traffic": True})
            self.assertEqual((status, reply["traffic"], app.traffic.calls_on, app.traffic_calls),
                             (200, True, True, True))

    def test_the_radio_still_waits_for_an_info_line_with_the_voice_off(self):
        # As it always did: an info pit call starts the radio's pause whether or not the voice said it.
        app = demo_app(mode=ENGINEER, voice_on=False)
        spoke = speak_once(app, pit=[Call("Rain starting.", urgent=False, kind="rain")],
                           traffic=[TrafficCall("GT3 traffic ahead.", 3.0, "slower", priority=voice.INFO)])
        self.assertEqual(spoke, ["Rain starting.", "GT3 traffic ahead."])


def run_demo(app, passes, step_s=1.0, at=None):
    """`passes` updates of the app's own loop on the demo race, `step_s` of the race each; the state
    after each. `at`: {pass number: a function to call just before that pass's poll}."""
    sim = getattr(app, "test_sim", None) or app.source
    app.test_sim = sim
    seen = []

    class Source:
        n = 0

        def poll(self):
            self.n += 1
            if self.n > 1:
                seen.append(json.loads(app.state_json))
            if self.n > passes:
                raise _EndLoop
            if at and self.n in at:
                at[self.n]()
            sim.step(step_s)
            return sim.snapshot()

        def track_outline(self):
            return sim.track_outline()

    app.source = Source()
    app.period = 0.0
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        try:
            app.run_forever()
        except _EndLoop:
            pass
    return seen


def speak_once(app, pit=(), radio=(), traffic=()):
    """One App._speak with these calls handed over by the three makers; what the radio was told had
    been said (Radio.spoke)."""
    snap = (getattr(app, "test_sim", None) or app.source).snapshot()
    state = app.engineer.update(snap)
    spoke = []
    real_radio, real_traffic = app.radio.update, app.traffic.update

    def radio_update(*a, **k):
        out = real_radio(*a, **k)
        app.radio.calls = list(radio)
        return out

    def traffic_update(*a, **k):
        out = real_traffic(*a, **k)
        app.traffic.calls = list(traffic)
        return out

    app.radio.update, app.traffic.update = radio_update, traffic_update
    app.calls.update = lambda state, **k: list(pit)
    app.radio.spoke = lambda words, now=None: spoke.append(str(words))
    app._speak(snap, state)
    return spoke


class SpeakTests(unittest.TestCase):
    def test_only_what_the_gate_lets_through_is_said_and_the_radio_does_not_wait_for_the_rest(self):
        app = demo_app()
        app._guide_lines = [trackguide.GuideLine("Turn 1. Brake early.", kind="tip", stale_s=2.0)]
        spoke = speak_once(
            app,
            pit=[Call("Yellow in sector two.", kind="yellow"), Call("Limiter.", kind="limiter"),
                 Call("Rain starting.", urgent=False, kind="rain")],
            radio=[RadioCall("1:52.3.", tag="lap_time"), RadioCall("Track limits, 3 of 4.", tag="limits")],
            traffic=[TrafficCall("Blue flag.", 3.0, "blue"),
                     TrafficCall("GT3 traffic ahead.", 3.0, "slower", priority=voice.INFO)])
        # The limiter first (urgent), then the guide's own line, after the pit calls.
        self.assertEqual(heard(app), ["Limiter.", as_said("Turn 1. Brake early.")])
        self.assertEqual(spoke, [])                                    # no pause for a line that was not said
        self.assertEqual(len([1 for _, f in app.radio_log.of("dropped") if f.get("why") == GUIDE_BLOCKED]), 6)
        self.assertEqual(app.speaker.last, "Turn 1. Brake early.")

    def test_the_lines_made_ahead_are_the_guides_and_the_limiters(self):
        app = demo_app()
        app.track_guide = trackguide.TrackGuide(True, layout=tgt.layout())
        got = []
        app.speaker.precache = lambda texts: got.append(tuple(texts))
        speak_once(app)
        (texts,) = got
        self.assertEqual(texts[:2], ("Limiter.", "Limiter off."))
        self.assertIn(OPENING, texts)
        self.assertIn(ON_WORDS, texts)
        self.assertIn("First Corner. Brake at the 100 board.", texts)
        self.assertLessEqual(len(texts), server.GUIDE_PREMAKE_MAX)
        self.assertFalse([t for t in texts if "traffic" in t.lower() or "car ahead" in t.lower()])
        # A long layout is cut to the lines heard first, the limiter's two always among them.
        big = tgt.layout()
        big["c"] = [dict(c, n=str(i), say=None, name=None, tips={"all": [f"Tip {i} one.", f"Tip {i} two."]})
                    for i in range(1, 121) for c in big["c"][:1]]
        app.track_guide = trackguide.TrackGuide(True, layout=big)
        app._guide_premade = (float("-inf"), ())
        speak_once(app)
        texts = got[-1]
        self.assertEqual(len(texts), server.GUIDE_PREMAKE_MAX)
        self.assertEqual(texts[:2], ("Limiter.", "Limiter off."))
        self.assertIn("Turn 1. Tip 1 one.", texts)
        self.assertNotIn("Turn 120. Tip 120 two.", texts)


class SwitchTests(unittest.TestCase):
    """The call makers that have a switch are off for the session, and nothing is saved by that."""

    def test_the_makers_are_off_whatever_the_ticks_say(self):
        saved = []
        with mock.patch.object(server, "save_traffic", lambda *a, **k: saved.append(("traffic", a))), \
                mock.patch.object(server.bernie, "save_ask", lambda *a, **k: saved.append(("ask", a))), \
                mock.patch.object(server.voice, "save_voice", lambda *a, **k: saved.append(("voice", a))):
            app = demo_app()
            self.assertEqual(saved, [])
        r = app.radio
        self.assertEqual((r.lap_calls, r.gap_calls, r.tyre_calls, r.temp_calls, r.out_calls, r.pace_calls,
                          r.limits_calls), (False,) * 7)
        self.assertTrue(r.close_calls)                                 # (a car alongside still holds a warning)
        c = app.calls
        self.assertEqual((c.gap_calls, c.sector_calls, c.plan_calls), (False, False, False))
        self.assertFalse(app.traffic.calls_on)
        self.assertEqual(app.traffic.phrases(), ())
        self.assertFalse(app.bernie.on)
        # The driver's own choices are still what they were, for the next start as race engineer.
        self.assertTrue(app.traffic_calls)
        self.assertEqual(app.radio_calls, {k: True for k in server.RADIO_CALLS})
        self.assertIsInstance(app.track_guide, trackguide.TrackGuide)

    def test_a_new_session_keeps_them_off_and_starts_a_new_guide(self):
        app = demo_app()
        first = app.track_guide
        app._guide_said = "Turn 1. Brake early."
        app._new_engineer()
        self.assertIsNot(app.track_guide, first)
        self.assertIsNone(app._guide_said)
        self.assertFalse(app.traffic.calls_on)
        self.assertFalse(app.bernie.on)
        self.assertFalse(app.radio.lap_calls)

    def test_the_voice_post_does_not_turn_the_traffic_calls_on(self):
        saved = []
        app = demo_app()
        with mock.patch.object(server, "save_traffic", lambda path, on: saved.append(on)):
            status, reply = app.set_voice({"traffic": True})
        self.assertEqual((status, reply["traffic"]), (200, True))
        self.assertFalse(app.traffic.calls_on)                         # this run's stay off
        self.assertTrue(app.traffic_calls)                             # the choice is kept as ever
        self.assertEqual(saved, [True])


class KeyTests(unittest.TestCase):
    def setUp(self):
        self.app = demo_app()
        run_demo(self.app, passes=3)
        self.app.speaker.lines.clear()                                 # ("Track Guide Mode disabled." was said)

    def test_the_repeat_key_says_the_last_guide_line_again(self):
        app = self.app
        self.assertEqual(app._guide_said, DISABLED_WORDS)
        app._guide_lines = [trackguide.GuideLine("Hairpin. Brake early.", kind="tip")]
        app._guide_speak()
        self.assertTrue(app._say(Call("Limiter.", kind="limiter"), src="pit", urgent=True))
        self.assertEqual(app.speaker.last, "Limiter.")                 # the voice's own last line...
        app.speaker.lines.clear()
        self.assertEqual(app.key_action("repeat"), (True, "Hairpin. Brake early."))    # ...is not what is repeated
        (line,) = app.speaker.lines
        self.assertEqual((line.text, line.tag, line.urgent), ("Hairpin. Brake early.", "guide", False))
        self.assertTrue(app.radio_log.of("made")[-1][1]["repeat"])
        self.assertEqual(app.key_action("repeat"), (True, "Hairpin. Brake early."))    # and again

    def test_the_repeat_key_with_nothing_said_yet_says_nothing(self):
        app = demo_app()
        self.assertEqual(app.key_action("repeat"), (False, ""))
        self.assertEqual(heard(app), [])
        self.assertEqual(app.radio_log.rows, [])

    def test_the_repeat_key_never_says_the_stop_or_the_brief(self):
        app = self.app
        app._guide_said = None
        with mock.patch.object(App, "stop_words", lambda self: "Box in 3 laps. Fuel ratio 0.82."):
            self.assertEqual(app.key_action("repeat"), (False, ""))
        self.assertEqual(heard(app), [])

    def test_every_other_key_says_nothing_and_does_nothing(self):
        app = self.app
        picked, pressed = [], []
        app.engineer.select_plan = lambda *a, **k: picked.append(a)
        app.bernie.press = lambda: pressed.append(1) or "ask"
        app.radio.report = lambda *a, **k: self.fail("a report was worked out")
        app.radio.lap_report = lambda *a, **k: self.fail("a report was worked out")
        rows = len(app.radio_log.rows)
        for action in keys.ACTIONS:
            if action in ("voice", "repeat"):
                continue
            self.assertEqual(app.key_action(action), (False, ""), action)
        self.assertEqual(app.key_action("no such key"), (False, ""))
        self.assertEqual(heard(app), [])
        self.assertEqual((picked, pressed), ([], []))
        self.assertEqual(len(app.radio_log.rows), rows)
        self.assertIsNone(app.engineer._locked)


class BernieTests(unittest.TestCase):
    """Ask Bernie in Track Guide Mode: the key and the buttons say nothing and Claude is not asked."""

    def setUp(self):
        self.app = demo_app()
        self.asked = []
        self.app.strategist.ask_once = lambda *a, **k: self.asked.append(a) or {}
        run_demo(self.app, passes=3)
        self.app.speaker.lines.clear()

    def post(self, body):
        data = json.dumps(body).encode()
        return self.app.bernie_post({"Content-Length": str(len(data)), "Host": "127.0.0.1:8765"}, io.BytesIO(data).read)

    def test_the_key_and_the_buttons(self):
        app = self.app
        saved = []
        with mock.patch.object(server.bernie, "claude_usable", lambda s: True), \
                mock.patch.object(server.bernie, "save_ask", lambda *a, **k: saved.append(a)):
            self.assertEqual(app.key_action("ask"), (False, ""))
            self.assertEqual(app.ask_bernie("key"), (False, ""))
            self.assertEqual(app.lock_bernie("key"), (False, ""))
            for body in ({"action": "ask"}, {"action": "lock"}, {"on": True}, {"on": False}):
                status, reply = self.post(body)
                self.assertEqual((status, reply["ok"], reply["error"]), (409, False, GUIDE_NO_BERNIE), body)
                self.assertFalse(reply["bernie"]["on"])
            for _ in range(3):
                app._bernie_tick()
            run_demo(app, passes=5)
        self.assertEqual(self.asked, [])                               # no call to Claude
        self.assertEqual(saved, [])                                    # and the switch was not saved
        self.assertEqual((app.bernie.on, app.bernie.phase, app.bernie._job), (False, "idle", None))
        self.assertEqual(heard(app), [])
        self.assertEqual(json.loads(app.state_json)["bernie"]["on"], False)

    def test_a_bad_body_is_still_a_bad_body(self):
        status, reply = self.app.bernie_post({"Content-Length": "0", "Host": "127.0.0.1:8765"}, io.BytesIO(b"").read)
        self.assertEqual(status, 400)

    def test_in_race_engineer_mode_the_key_still_asks(self):
        app = demo_app(mode=ENGINEER)
        done, words = app.key_action("ask")
        self.assertIn(words, ("We are checking.", "No data yet."))
        self.assertEqual(heard(app), [words])


class Link(Strategist):
    """A Claude link that is up (a key loaded) whose calls are only counted: nothing is ever sent."""

    def __init__(self):
        super().__init__(enabled=False)
        self.enabled, self._client = True, object()
        self.started, self.once = [], []

    def _start(self, summary, plans, sig, now, seen, trigger, incident):
        self.started.append(trigger)
        self._last_call, self._last_trigger = now, seen

    def ask_once(self, *a, **k):
        self.once.append(a)
        return {}


class ClaudeTests(unittest.TestCase):
    """No call to Claude in Track Guide Mode, so nothing is paid for plans nobody sees or hears: the
    session's engineer has a link that is off (its plan picker, its re-check after a hit, its rain
    check). The app keeps its own link, for the key's tick. The race engineer asks as ever."""

    def app(self, mode, session=None):
        link = Link()
        app = App(lambda: Simulator(race_minutes=30, speed=20.0, seed=7, session=session), log_dir=None,
                  use_claude=False, mode=mode, strategist=link)
        app.speaker = QuietSpeaker(on=True)
        return app, link

    def test_the_engineer_of_the_mode_has_a_link_that_is_off(self):
        app, link = self.app(GUIDE)
        self.assertIs(app.strategist, link)                            # the app's own: the key and its tick
        self.assertIs(app.bernie.strategist, link)
        self.assertTrue(link.available)
        for _ in range(2):                                             # at the start, and at a new session
            mine = app.engineer.strategist
            self.assertIsNot(mine, link)
            self.assertEqual((mine.enabled, mine.available), (False, False))
            self.assertIs(app.engineer.rain.strategist, mine)
            self.assertFalse(app.engineer.rain.usable())
            app._new_engineer()

    def test_a_whole_demo_race_asks_claude_nothing(self):
        app, link = self.app(GUIDE)
        seen = run_demo(app, passes=200, step_s=2.0)
        self.assertGreaterEqual(max(len(s["plans"]) for s in seen), 2)     # there were plans to pick among
        self.assertEqual((link.started, link.once), ([], []))
        self.assertEqual(seen[-1]["call"]["source"], "calculated")
        self.assertEqual(seen[-1]["track_guide"]["status"], "disabled")
        self.assertIsNone(app.error)
        # A hit's re-check (Engineer: strategist.request) is not kept to be sent either.
        app.engineer.strategist.request("incident 1: spin on lap 3", 1)
        self.assertIsNone(app.engineer.strategist._pending)
        # The pages and the start window still have the app's own link (the "Key loaded" tick).
        self.assertEqual(json.loads(app.state_json)["claude"], app.claude_state())

    def test_a_practice_session_asks_claude_nothing(self):
        app, link = self.app(GUIDE, session=1)
        run_demo(app, passes=200, step_s=2.0)
        self.assertEqual((link.started, link.once), ([], []))

    def test_the_race_engineer_still_asks_as_ever(self):
        app, link = self.app(ENGINEER)
        self.assertIs(app.engineer.strategist, link)
        self.assertIs(app.engineer.rain.strategist, link)
        seen = run_demo(app, passes=200, step_s=2.0)
        self.assertGreaterEqual(max(len(s["plans"]) for s in seen), 2)
        self.assertTrue(link.started)                                  # the plan picker was asked
        app._new_engineer()
        self.assertIs(app.engineer.strategist, link)


class ServerTests(unittest.TestCase):
    """The addresses, on a real server on 127.0.0.1."""

    def serve(self, app):
        port = free_port()
        httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return f"http://127.0.0.1:{port}"

    def get(self, base, path):
        with urllib.request.urlopen(base + path, timeout=5) as resp:
            return json.loads(resp.read())

    def post(self, base, path, body):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    def test_health_says_the_mode(self):
        self.assertEqual(self.get(self.serve(demo_app()), "/api/health")["mode"], "track-guide")
        self.assertEqual(self.get(self.serve(demo_app(mode=ENGINEER)), "/api/health")["mode"], "engineer")

    def test_health_from_an_app_with_no_mode_is_the_race_engineer(self):
        app = demo_app(mode=ENGINEER)
        del app.mode                                                   # (as the tests' stand-in Apps)
        self.assertEqual(self.get(self.serve(app), "/api/health")["mode"], "engineer")

    def test_the_data_run_and_the_race_plan_are_refused_in_plain_words(self):
        app = demo_app()
        run_demo(app, passes=3)
        app.speaker.lines.clear()
        base = self.serve(app)
        started, kept = [], []
        app.set_data_run = lambda *a, **k: started.append(a) or (True, "")
        app.set_race_plan = lambda plan: kept.append(plan)
        app.plan_use = lambda plan_id: kept.append(plan_id) or (200, {"ok": True})
        for body in ({"on": True}, {"on": True, "minutes": 60}, {"on": False}):
            status, reply = self.post(base, "/api/datarun", body)
            self.assertEqual((status, reply["ok"], reply["error"]), (409, False, GUIDE_NO_DATARUN), body)
        for body in ({"use": "abcdefghijkl"}, {"clear": True}, {"plan": {"game": "lmu"}}):
            status, reply = self.post(base, "/api/plan", body)
            self.assertEqual((status, reply["ok"], reply["error"]), (409, False, GUIDE_NO_PLAN), body)
        self.assertEqual((started, kept), ([], []))
        self.assertEqual(heard(app), [])
        for words in (GUIDE_NO_DATARUN, GUIDE_NO_PLAN, GUIDE_NO_BERNIE):
            self.assertTrue(words.startswith("Track Guide Mode is on"), words)
        # A body that is not right is still told so, as ever.
        self.assertEqual(self.post(base, "/api/datarun", [1])[0], 400)
        # The key address: nothing said for a report key, the voice key as ever.
        status, reply = self.post(base, "/api/key", {"action": "gaps"})
        self.assertEqual((status, reply["done"], reply["said"]), (200, False, ""))
        status, reply = self.post(base, "/api/bernie", {"action": "ask"})
        self.assertEqual((status, reply["error"]), (409, GUIDE_NO_BERNIE))
        self.assertEqual(heard(app), [])
        state = self.get(base, "/api/state")
        self.assertEqual(state["track_guide"]["status"], "disabled")

    def test_in_race_engineer_mode_they_are_not_refused_for_the_mode(self):
        app = demo_app(mode=ENGINEER, voice_on=False)
        base = self.serve(app)
        for path, body in (("/api/datarun", {"on": False}), ("/api/plan", {"clear": True})):
            status, reply = self.post(base, path, body)
            self.assertNotIn("Track Guide Mode", str(reply.get("error")), path)

    def test_the_waiting_state_keeps_the_guides_screen_up(self):
        app = demo_app()
        app._wait("Waiting for Le Mans Ultimate")
        tg = json.loads(app.state_json)["track_guide"]
        self.assertEqual((tg["on"], tg["status"], tg["reason"], tg["next"], tg["last"]),
                         (True, "waiting", None, None, None))
        self.assertEqual(tg["warmup"], {"crossings": 0, "label": "Out lap"})


class DemoRaceTests(unittest.TestCase):
    """The demo race is not Le Mans Ultimate, and a race with other cars: the mode comes out DISABLED,
    says so once, and nothing else is said."""

    def test_the_demo_race_is_disabled_and_silent(self):
        app = demo_app()
        seen = run_demo(app, passes=400, step_s=2.0)
        self.assertEqual(heard(app), [DISABLED_WORDS])                 # once, and nothing else in 13 minutes
        self.assertEqual(app.speaker.last, DISABLED_WORDS)
        tg = seen[-1]["track_guide"]
        self.assertEqual((tg["on"], tg["status"], tg["reason"]), (True, "disabled", trackguide.WHY_GAME))
        self.assertEqual((tg["next"], tg["last"]), (None, DISABLED_WORDS))
        self.assertTrue(all(s["track_guide"]["status"] == "disabled" for s in seen))
        self.assertEqual(seen[-1]["voice"]["last"], DISABLED_WORDS)
        self.assertGreater(seen[-1]["player"]["lap"], 3)               # the race went on meanwhile
        self.assertIsNone(app.error)
        # What the race engineer would have said was stopped at the gate, in the radio log.
        self.assertTrue([1 for _, f in app.radio_log.of("dropped") if f.get("why") == GUIDE_BLOCKED])

    def test_the_same_race_as_race_engineer_says_plenty(self):
        app = demo_app(mode=ENGINEER)
        seen = run_demo(app, passes=400, step_s=2.0)
        self.assertGreater(len(heard(app)), 5)
        self.assertNotIn(DISABLED_WORDS, heard(app))
        self.assertIsNone(seen[-1]["track_guide"])

    def test_a_practice_session_of_the_demo_is_disabled_too(self):
        app = App(lambda: Simulator(race_minutes=30, speed=20.0, session=1), log_dir=None, use_claude=False,
                  mode=GUIDE)
        app.speaker = QuietSpeaker(on=True)
        seen = run_demo(app, passes=30)
        self.assertEqual(heard(app), [DISABLED_WORDS])
        self.assertEqual(seen[-1]["track_guide"]["reason"], trackguide.WHY_GAME)


class Driven(tgt.Car):
    """The made-up car of test_trackguide, driven without a TrackGuide of its own: each update is kept
    as a snapshot, for the app's loop to read one by one."""

    def __init__(self, **kw):
        super().__init__(guide=trackguide.TrackGuide(False), **kw)
        self.snaps = []

    def tick(self):
        self.snaps.append(self.snapshot())
        self.t += self.dt
        return []


def run_snaps(app, snaps, watch=None):
    """The app's own loop over made-up snapshots, one a pass; `watch(n, state)` after each pass."""
    class Source:
        n = 0
        session_id = getattr(app.source, "session_id", None)

        def poll(self):
            if self.n and watch is not None:
                watch(self.n, json.loads(app.state_json))
            if self.n >= len(snaps):
                raise _EndLoop
            self.n += 1
            return snaps[self.n - 1]

        def track_outline(self):
            return []

    app.source = Source()
    app._session_id = Source.session_id
    app.period = 0.0
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
        try:
            app.run_forever()
        except _EndLoop:
            pass
    return out.getvalue(), err.getvalue()


def practice_app(lay=None, **kw):
    """The app in Track Guide Mode with the made-up layout as its corner data, ready for a made-up
    Le Mans Ultimate practice session."""
    lay = tgt.layout() if lay is None else lay
    patch = mock.patch.object(server.trackcorners, "lookup", lambda name, length_m, **k: lay)
    patch.start()
    return demo_app(**kw), patch


class PracticeRunTests(unittest.TestCase):
    """A whole run through the app's own loop: out of the garage, the out-lap and three laps, the
    guide on at the fourth crossing, and the first tip."""

    def drive(self):
        car = Driven()
        car.leave_garage()
        car.laps_on_track(4)
        car.to(640.0)                  # past the first corner (its slowest point is at 600 m)
        return car

    def test_from_the_garage_to_the_first_tip(self):
        app, patch = practice_app()
        self.addCleanup(patch.stop)
        car = self.drive()
        seen = {}

        def watch(n, state):
            tg = state.get("track_guide")
            seen.setdefault("all", []).append((tg or {}).get("status"))
            seen.setdefault(("first", (tg or {}).get("status")), (n, tg))
            seen["last"] = state

        out, err = run_snaps(app, car.snaps, watch)
        self.assertEqual(err, "")
        self.assertIsNone(app.error)
        said = [line.text for line in app.speaker.lines]
        self.assertEqual(said, [as_said(OPENING), as_said(ON_WORDS), "First Corner. Trail the brake in."])
        # Nothing but the guide's own lines was said in the whole run: no lap time, no gap, no fuel.
        self.assertTrue(all(line.tag == "guide" and not line.urgent for line in app.speaker.lines), said)
        # The screens' state went from waiting through the warm-up to guiding, never back.
        order = [s for i, s in enumerate(seen["all"]) if i == 0 or s != seen["all"][i - 1]]
        self.assertEqual(order, ["waiting", "warmup", "guiding"])
        n_warm, warm = seen[("first", "warmup")]
        self.assertEqual(warm["warmup"], {"crossings": 0, "label": "Out lap"})
        self.assertEqual(warm["last"], OPENING)
        self.assertEqual(warm["layout"], "Test Circuit")
        n_guide, guiding = seen[("first", "guiding")]
        self.assertEqual(guiding["warmup"]["crossings"], 4)
        self.assertEqual(guiding["last"], ON_WORDS)
        self.assertGreater(guiding["corners"], 4)
        last = seen["last"]["track_guide"]
        self.assertEqual(last["status"], "guiding")
        self.assertEqual(last["last"], "First Corner. Trail the brake in.")
        self.assertEqual(seen["last"]["voice"]["last"], "First Corner. Trail the brake in.")
        self.assertEqual(app._guide_said, "First Corner. Trail the brake in.")
        # The tip went to the voice before the braking point, with the moment it stops being true.
        tip = app.speaker.lines[2]
        self.assertEqual(tip.priority, voice.INFO)
        self.assertTrue(tip.until and tip.until.get("track") and "at" in tip.until, tip.until)
        self.assertIsNotNone(tip.stale_s)
        # The repeat key says that tip again.
        self.assertEqual(app.key_action("repeat"), (True, "First Corner. Trail the brake in."))

    def test_the_crossings_are_counted_one_by_one(self):
        app, patch = practice_app()
        self.addCleanup(patch.stop)
        car = Driven()
        car.leave_garage()
        car.laps_on_track(2)
        car.to(500.0)
        labels = []

        def watch(n, state):
            label = state["track_guide"]["warmup"]["label"]
            if not labels or labels[-1] != label:
                labels.append(label)

        run_snaps(app, car.snaps, watch)
        self.assertEqual(labels, ["Out lap", "Lap 1 of 3", "Lap 2 of 3"])
        self.assertEqual([line.text for line in app.speaker.lines], [as_said(OPENING)])

    def test_a_puncture_on_the_way_round_is_said_short_by_the_apps_own_pit_calls(self):
        # The app's own PitCalls and its own _speak, on the engineer's state of the practice lap with
        # a puncture put in it: the warning and "Box this lap." go to the voice, urgent, and nothing else.
        app, patch = practice_app()
        self.addCleanup(patch.stop)
        car = Driven()
        car.leave_garage()
        car.go(900.0)
        run_snaps(app, car.snaps)
        app.speaker.lines.clear()
        state = json.loads(app.state_json)
        self.assertFalse(state["player"]["in_pit"])
        state["tyres"] = dict(state.get("tyres") or {}, punctured=["FL"], failed=[])
        app._speak(car.snaps[-1], state)
        (line,) = app.speaker.lines
        self.assertEqual((line.text, line.urgent, line.tag), ("Puncture, front left. Box this lap.", True, None))
        self.assertEqual(app.speaker.last, "Puncture, front left. Box this lap.")
        made = [f for _, f in app.radio_log.of("made") if f.get("tag") == "puncture"]
        self.assertEqual(len(made), 1)
        self.assertTrue(made[0]["words"].startswith("Puncture, front left."))
        # The repeat key still says the guide's line, not the puncture.
        self.assertEqual(app.key_action("repeat"), (True, OPENING))

    def test_another_car_on_track_disables_it_and_only_the_safety_calls_remain(self):
        app, patch = practice_app()
        self.addCleanup(patch.stop)
        car = Driven()
        car.others = [tgt.other_car(in_pit=False)]
        car.leave_garage()
        car.go(400.0)
        states = []
        run_snaps(app, car.snaps, lambda n, state: states.append(state["track_guide"]))
        self.assertEqual([line.text for line in app.speaker.lines], [DISABLED_WORDS])
        self.assertEqual((states[-1]["status"], states[-1]["reason"]), ("disabled", trackguide.WHY_CARS))
        # Disabled, the gate is the same: the limiter still speaks, a yellow does not.
        self.assertTrue(app._say(Call("Limiter off.", kind="limiter"), src="pit", urgent=True))
        self.assertFalse(app._say(Call("Yellow in sector two.", kind="yellow"), src="pit", urgent=True))
        self.assertEqual([line.text for line in app.speaker.lines], [DISABLED_WORDS, "Limiter off."])

    def test_a_race_in_le_mans_ultimate_is_disabled(self):
        app, patch = practice_app()
        self.addCleanup(patch.stop)
        car = Driven(session=10)
        car.leave_garage()
        states = []
        run_snaps(app, car.snaps, lambda n, state: states.append(state["track_guide"]))
        self.assertEqual([line.text for line in app.speaker.lines], [DISABLED_WORDS])
        self.assertEqual(states[-1]["reason"], trackguide.WHY_SESSION)


class FaultTests(unittest.TestCase):
    def test_a_fault_in_the_guide_does_not_stop_the_loop(self):
        app = demo_app()
        run_demo(app, passes=3)
        good = json.loads(app.state_json)["track_guide"]
        calls = []

        def bad(snap, state=None):
            calls.append(1)
            raise RuntimeError("guide fault")

        app.track_guide.update = bad
        said = len(app.speaker.lines)
        seen = run_demo(app, passes=6)
        self.assertGreaterEqual(len(calls), 6)
        self.assertIsNone(app.error)                                   # the loop went on
        self.assertEqual(seen[-1]["track_guide"], good)                # the screens keep what they showed
        self.assertNotIn("error", seen[-1])
        self.assertGreater(seen[-1]["session"]["elapsed_s"], seen[0]["session"]["elapsed_s"])
        self.assertEqual(len(app.speaker.lines), said)                 # and nothing was said for it

    def test_a_fault_in_the_tick_itself_is_caught_too(self):
        app = demo_app()
        run_demo(app, passes=3)
        shown = app._guide_shown
        app._guide_tick = mock.Mock(side_effect=RuntimeError("tick fault"))
        seen = run_demo(app, passes=3)
        self.assertIsNone(app.error)
        self.assertEqual(seen[-1]["track_guide"], shown)

    def test_a_guide_that_gives_lines_the_voice_cannot_say_is_safe(self):
        app = demo_app()
        app._guide_lines = ["", trackguide.GuideLine("Turn 2.", kind="tip")]
        app._guide_speak()
        self.assertEqual(heard(app), [as_said("Turn 2.")])


class RunPyTests(unittest.TestCase):
    """run.py's --mode reaches the app."""

    def start(self, *argv):
        import run
        seen = {}

        class FakeApp:
            def __init__(self, make_source, **kw):
                seen.update(kw)

        class Out(io.StringIO):
            def reconfigure(self, **kw):
                pass

        with mock.patch.object(run, "App", FakeApp), mock.patch.object(run, "serve", lambda *a, **k: None), \
                mock.patch.object(sys, "argv", ["run.py", "--source", "sim", "--no-claude", "--voice", "off",
                                                "--no-update-check", *argv]), \
                contextlib.redirect_stdout(Out()), contextlib.redirect_stderr(io.StringIO()):
            run.main()
        return seen

    def test_the_default_is_the_race_engineer(self):
        import run
        self.assertEqual(run.MODES, ("engineer", "track-guide"))
        self.assertEqual((run.MODES[0], run.MODES[1]), (server.MODE_ENGINEER, server.MODE_TRACK_GUIDE))
        self.assertEqual(self.start()["mode"], "engineer")
        self.assertEqual(self.start("--mode", "engineer")["mode"], "engineer")

    def test_track_guide(self):
        self.assertEqual(self.start("--mode", "track-guide")["mode"], "track-guide")

    def test_another_word_is_refused_at_start_up(self):
        with self.assertRaises(SystemExit) as cm:
            self.start("--mode", "guide")
        self.assertEqual(cm.exception.code, 2)


class PitCallsTests(unittest.TestCase):
    """pitcalls.Call's kind and short: labels only, the words of every call are as they were."""

    def test_a_call_made_as_before_has_neither(self):
        call = Call("Box this lap.", True, 3.0, 7, 1.0, {"lap": 3}, {"track": True})
        self.assertEqual((call.urgent, call.stale_s, call.cid, call.worded_at, call.figures, call.until),
                         (True, 3.0, 7, 1.0, {"lap": 3}, {"track": True}))
        self.assertEqual((call.kind, call.short), (None, None))

    def test_the_kinds_of_the_calls_pitcalls_makes(self):
        self.assertEqual(pitcalls.SHORT_KINDS, ("puncture", "lost", "failed"))
        self.assertEqual(pitcalls.SHORT_BOX, "Box this lap.")
        calls, said = PitCalls(), []
        for i in range(8):                                             # (a box call settles first: 2.5 s)
            state = test_punctures.make_state(lap=7, take=test_punctures.stop(7))
            state["session"]["elapsed_s"] = 100.0 + i * 0.5
            said += calls.update(state)
        (call,) = said
        self.assertEqual((call.kind, call.short), ("box", None))       # a box call has no short words
        self.assertTrue(str(call).startswith("Box this lap. Fuel, 40 litres."))

    def test_the_short_words_never_change_what_the_race_engineer_says(self):
        take = test_punctures.stop(7, new_tyres=True, corners=["RL", "RR"])
        calls = PitCalls()
        said = calls.update(test_punctures.make_state(lap=7, punctured=["RL"], take=take))
        self.assertEqual(said, ["Puncture, rear left. Box this lap. Fuel, 40 litres. Rear Tyres. Keep Fronts."])
        self.assertEqual(said[0].until, {"track": True})

    def test_with_the_pits_closed_the_warning_keeps_its_own_words(self):
        state = test_punctures.make_state(lap=7, punctured=["FL"])
        state["session"]["pits_closed"] = True
        (call,) = PitCalls().update(state)
        self.assertEqual(str(call), "Puncture, front left. Pits closed.")
        self.assertEqual((call.kind, call.short), ("puncture", None))
        app = demo_app()
        self.assertTrue(app._say(call, src="pit", urgent=True))
        self.assertEqual(heard(app), ["Puncture, front left. Pits closed."])


class SourceTextTests(unittest.TestCase):
    def test_the_files_keep_their_line_endings_and_hold_nothing_personal(self):
        for name in ("run.py", "race_engineer/server.py", "race_engineer/pitcalls.py",
                     "tests/test_trackguide_wiring.py"):
            raw = (ROOT / name).read_bytes()
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), name)   # no bare LF
            self.assertNotIn(b"192.168." + b"2.", raw, name)           # only the example address, if any


if __name__ == "__main__":
    unittest.main()
